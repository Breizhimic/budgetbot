"""Ligne de commande de BudgetBot.

Flux nominal, a rejouer a chaque nouveau releve :

    python -m budgetbot importer data/incoming/releve.csv
    python -m budgetbot valider          # ouvre l'interface locale
    python -m budgetbot rapport

Chaque commande est independante et ne fait rien d'irreversible sans le dire.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import (apprentissage, budget as mod_budget, categorisation,
               configuration, ingestion, profils, rapport as mod_rapport,
               stockage, virements_internes)
from .budget import STATUT_ALERTE, STATUT_WARNING
from .configuration import ErreurConfig
from .ingestion import ErreurIngestion
from .profils import ErreurProfil

TRAIT = "-" * 72


def _titre(texte: str) -> None:
    print(f"\n{texte}\n{TRAIT}")


def _signe(valeur: float) -> str:
    """« +12.30 », « -4.00 », et « +0.00 » plutot que « -0.00 »."""
    return f"{round(valeur, 2) + 0.0:+.2f}"


def _charger(args) -> configuration.Config:
    configuration.preparer_dossiers()
    return configuration.charger(getattr(args, "config", None),
                                 getattr(args, "regles", None))


def _db(args) -> Path | None:
    return Path(args.db) if getattr(args, "db", None) else None


def _resoudre_profil(args) -> None:
    """--profil marie  ->  --config/--regles/--db du dossier de ce profil.

    Traduire en chemins absolus des maintenant a un avantage : le service
    lance en arriere-plan les recoit tels quels (voir _options_globales),
    sans avoir a resoudre le profil une seconde fois.
    """
    cle = getattr(args, "profil", None)
    if not cle:
        return
    explicites = [nom for nom in ("config", "regles", "db")
                  if getattr(args, nom, None)]
    if explicites:
        raise ErreurProfil(
            "--profil ne se combine pas avec "
            + ", ".join(f"--{nom}" for nom in explicites) + ".")
    profil = profils.trouver(cle)
    if profil.principal:
        return
    args.config = str(profil.chemin_config)
    args.regles = str(profil.chemin_regles)
    args.db = str(profil.chemin_db)


# ---------------------------------------------------------------------------
# importer
# ---------------------------------------------------------------------------
def cmd_importer(args) -> int:
    config = _charger(args)
    conn = stockage.connexion(_db(args))
    try:
        try:
            lignes, detection, empreinte = ingestion.lire_releve(
                Path(args.fichier), config, compte=args.compte)
        except ErreurIngestion as exc:
            print(f"\nERREUR de lecture du CSV :\n{exc}\n", file=sys.stderr)
            return 2

        _titre("Détection du format")
        print(detection.texte())

        precedent = stockage.import_deja_vu(conn, empreinte)
        if precedent and not args.forcer:
            print(f"\n  Ce fichier a déjà été importé le {precedent['cree_le'][:10]} "
                  f"(import #{precedent['id']}).")
            print("  Les doublons seront ignorés de toute façon ; "
                  "utilise --forcer pour réimporter sans ce message.")

        lignes, compteur = categorisation.categoriser_lot(lignes, config, conn)

        _titre("Catégorisation proposée")
        etiquettes = {"appris": "règles apprises (tes corrections)",
                      "regle": "règles de config/rules.yaml",
                      "ml": "classifieur de secours",
                      "defaut": "non reconnues -> à classer"}
        for source, nb in compteur.items():
            if nb:
                print(f"  {nb:>4}  {etiquettes.get(source, source)}")

        if args.simulation:
            print("\n  Mode simulation (--simulation) : rien n'a été écrit en base.")
            _apercu(lignes, config)
            return 0

        dates = sorted(l["date_op"] for l in lignes)
        import_id = stockage.enregistrer_import(
            conn, Path(args.fichier).name, empreinte, len(lignes),
            dates[0], dates[-1])
        nouvelles, doublons = stockage.inserer_transactions(conn, lignes, import_id)
        stockage.cloturer_import(conn, import_id, nouvelles, doublons)
        appariees = virements_internes.apparier(conn, config)

        _titre("Import terminé")
        print(f"  {nouvelles} nouvelle(s) opération(s) enregistrée(s)")
        if appariees:
            print(f"  {appariees} ligne(s) reconnue(s) comme virement interne "
                  f"(exclues des dépenses et revenus)")
        print(f"  {doublons} doublon(s) ignoré(s)")
        print(f"  période : {dates[0]} -> {dates[-1]}")

        attente = stockage.nb_a_valider(conn)
        print(f"\n  {attente} opération(s) en attente de validation.")
        print("  Prochaine étape :  python -m budgetbot valider")
        return 0
    finally:
        conn.close()


def _apercu(lignes: list[dict], config) -> None:
    """Apercu masque : cette sortie peut finir dans un fichier de log."""
    from .normalisation import masquer
    print("\n  Aperçu (10 premières lignes, libellés masqués) :")
    for l in lignes[:10]:
        print(f"    {l['date_op']}  {l['montant']:>9.2f}  "
              f"{masquer(l['libelle']):<28}  -> "
              f"{config.libelle_categorie(l['categorie'])} ({l['source']})")


# ---------------------------------------------------------------------------
# valider
# ---------------------------------------------------------------------------
def cmd_valider(args) -> int:
    config = _charger(args)
    conn = stockage.connexion(_db(args))
    try:
        attente = stockage.nb_a_valider(conn)
    finally:
        conn.close()

    if not attente and not args.forcer:
        print("\n  Rien à valider. Importe d'abord un relevé :")
        print("    python -m budgetbot importer mon_releve.csv\n")
        return 0

    print(f"\n  {attente} opération(s) à valider.")
    from . import web
    web.lancer(config, _db(args), ouvrir=not args.sans_navigateur)
    return 0


# ---------------------------------------------------------------------------
# rapport
# ---------------------------------------------------------------------------
def cmd_rapport(args) -> int:
    config = _charger(args)
    conn = stockage.connexion(_db(args))
    try:
        mois = args.mois
        if not mois:
            disponibles = stockage.mois_disponibles(conn)
            if not disponibles:
                print("\n  Aucune opération en base. Importe d'abord un relevé.\n")
                return 1
            mois = disponibles[0]

        if not mod_budget.code_periode_valide(mois):
            print(f"\n  Période invalide : {mois!r} (attendu AAAA-MM, AAAA ou tout)\n",
                  file=sys.stderr)
            return 2
        periode = mod_budget.construire_periode(conn, mois)
        attente = mod_budget.analyser_periode(conn, config, periode).nb_a_valider
        if attente and not args.forcer:
            print(f"\n  {attente} opération(s) de {mois} ne sont pas validées.")
            print("  Le rapport les inclura avec un avertissement.")
            print("  Pour les revoir d'abord :  python -m budgetbot valider")

        formats = ("html", "md") if args.format == "les-deux" else (args.format,)
        chemins = mod_rapport.generer(conn, config, mois, formats,
                                      anonymiser=args.anonymiser)

        _titre(f"Rapport — {mod_rapport.libelle_periode(mois)}")
        for cle, chemin in chemins.items():
            if cle.startswith("png_"):
                continue
            print(f"  {cle:<5} : {chemin}")

        synthese = mod_budget.analyser_periode(conn, config, periode)
        _resume_alertes(synthese, config)

        if args.ouvrir and "html" in chemins:
            import webbrowser
            webbrowser.open(chemins["html"].resolve().as_uri())
        return 0
    finally:
        conn.close()


def _resume_alertes(synthese, config) -> None:
    alertes = synthese.alertes()
    _titre("Alertes budgétaires")
    if not alertes:
        print("  Aucune catégorie en dérive.")
        return
    for ligne in alertes:
        print("  " + mod_budget.formater_alerte(ligne, config.devise))


# ---------------------------------------------------------------------------
# etat
# ---------------------------------------------------------------------------
def cmd_etat(args) -> int:
    if args.mois and not configuration.MOIS_VALIDE.match(args.mois):
        print(f"\n  Mois invalide : {args.mois!r} (attendu AAAA-MM, par exemple 2026-07)\n",
              file=sys.stderr)
        return 2
    config = _charger(args)
    conn = stockage.connexion(_db(args))
    try:
        stats = stockage.statistiques(conn)
        disponibles = stockage.mois_disponibles(conn)

        _titre("État de la base")
        print(f"  opérations         : {stats['transactions']}")
        print(f"  validées           : {stats['validees']}")
        print(f"  en attente         : {stats['a_valider']}")
        print(f"  règles apprises    : {stats['regles_apprises']}")
        print(f"  corrections        : {stats['corrections']}")
        print(f"  mois couverts      : {len(disponibles)}"
              + (f" ({disponibles[-1]} -> {disponibles[0]})" if disponibles else ""))
        impossibles = stockage.operations_date_impossible(conn)
        if impossibles:
            print(f"  dates impossibles  : {len(impossibles)} opération(s) hors de toute "
                  "période (à supprimer depuis le tableau de bord)")

        etat_ml = apprentissage.reentrainer(conn, config) if args.reentrainer else None
        if etat_ml:
            print(f"  classifieur        : {etat_ml['message']}")
        elif not apprentissage.sklearn_disponible():
            print("  classifieur        : scikit-learn non installé "
                  "(optionnel — les règles suffisent)")

        derniers = stockage.derniers_imports(conn, 5)
        if derniers:
            _titre("Derniers imports")
            for i in derniers:
                print(f"  #{i['id']:<3} {i['cree_le'][:16]}  {i['fichier']:<28} "
                      f"{i['nb_nouvelles']:>4} nouvelles, "
                      f"{i['nb_doublons']:>4} doublons")

        mois = args.mois or (disponibles[0] if disponibles else None)
        if mois:
            synthese = mod_budget.analyser_mois(conn, config, mois)
            _titre(f"Budget — {mod_rapport.libelle_mois(mois)}")
            for ligne in synthese.lignes_triees():
                if ligne.budget:
                    print("  " + mod_budget.formater_alerte(ligne, config.devise))
            print(f"\n  Dépenses {_signe(-synthese.total_depenses)} · "
                  f"Revenus {_signe(synthese.total_revenus)} · "
                  f"Excédent {round(synthese.solde, 2) + 0.0:.2f} {config.devise} · "
                  f"Épargne (hors excédent) {_signe(synthese.apport_epargne)}")
        return 0
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# regles
# ---------------------------------------------------------------------------
def cmd_regles(args) -> int:
    config = _charger(args)
    conn = stockage.connexion(_db(args))
    try:
        if args.oublier is not None:
            stockage.supprimer_regle_apprise(conn, args.oublier)
            print(f"  Règle #{args.oublier} supprimée.")
            return 0

        if args.ajouter:
            motif, _, categorie = args.ajouter.partition("=")
            if not categorie:
                print("  Format attendu : --ajouter MOTIF=categorie", file=sys.stderr)
                return 2
            etat = apprentissage.apprendre_motif(
                conn, config, motif.strip(), categorie.strip())
            print(f"  Règle « contient {motif.strip().upper()} » -> "
                  f"{categorie.strip()} : {etat}")
            return 0

        apprises = stockage.regles_apprises(conn)
        _titre(f"Règles apprises ({len(apprises)})")
        if not apprises:
            print("  Aucune. Corrige des opérations dans l'interface de "
                  "validation et elles apparaîtront ici.")
        else:
            for r in apprises:
                print(f"  #{r['id']:<4} [{r['type_motif']:<9}] "
                      f"{r['motif'][:38]:<40} -> {r['categorie']:<14} "
                      f"({r['occurrences']} utilisation(s))")

        _titre(f"Règles de configuration ({len(config.regles)})")
        for regle in config.regles:
            print(f"  p{regle.priorite:<4} {regle.nom:<32} -> {regle.categorie:<14} "
                  f"{len(regle.mots_cles)} mots-clés, {len(regle.regex)} regex")
        return 0
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# demo
# ---------------------------------------------------------------------------
def cmd_demo(args) -> int:
    from . import demo
    configuration.preparer_dossiers()
    cible = Path(args.sortie) if args.sortie else (
        configuration.DOSSIER_IMPORTS / "exemple_releve.csv")
    chemin = demo.generer_csv(cible, nb_mois=args.mois)

    _titre("Relevé d'exemple généré")
    print(f"  {chemin}")
    print("  Données 100 % synthétiques : enseignes publiques, montants tirés "
          "au sort.")
    print("  Format volontairement pénible (latin-1, ';', lignes de garde, "
          "Débit/Crédit séparés)")
    print("  pour éprouver la détection automatique.")
    print(f"\n  Essaie :  python -m budgetbot importer {chemin}")
    return 0


# ---------------------------------------------------------------------------
# reinitialiser
# ---------------------------------------------------------------------------
def cmd_reinitialiser(args) -> int:
    """Remet la base a zero. Ne touche JAMAIS aux releves deposes par l'utilisateur.

    Principe : on efface ce que BudgetBot a produit (transactions en base,
    rapports, modele), jamais ce qu'on lui a donne (les CSV de data/incoming).
    Une copie de la base est conservee avant effacement.
    """
    import shutil
    from datetime import datetime

    configuration.preparer_dossiers()
    chemin_db = _db(args) or configuration.CHEMIN_DB
    base_principale = chemin_db.resolve() == configuration.CHEMIN_DB.resolve()
    # Un profil a sa propre configuration : le garde-fou ci-dessous doit
    # alors interroger SON port, pas celui du profil principal.
    config_dediee = bool(getattr(args, "config", None))

    # Effacer une base sous un serveur en marche laisserait l'interface
    # ouverte afficher un etat incoherent et verrouiller des fichiers sous
    # Windows.
    if base_principale or config_dediee:
        from . import web
        cfg_web = _charger(args).web
        if web.port_occupe(cfg_web.get("host", "127.0.0.1"),
                           int(cfg_web.get("port", 8765))):
            print("\n  BudgetBot est en cours d'execution.")
            print("  Arrete-le d'abord (raccourci « Arrêter BudgetBot », ou "
                  "python -m budgetbot arreter), puis relance cette commande.\n")
            return 1

    conn = stockage.connexion(chemin_db)
    try:
        stats = stockage.statistiques(conn)
    finally:
        conn.close()

    dossier = configuration.dossier_rapports(chemin_db)
    modele = configuration.chemin_modele(chemin_db)

    _titre("Réinitialisation")
    print(f"  base               : {chemin_db}")
    print(f"  opérations         : {stats['transactions']}  -> effacées")
    print(f"  rapports générés   : {dossier}  -> effacés")
    print(f"  modèle ML          : {modele}  -> effacé")
    if args.tout:
        print(f"  règles apprises    : {stats['regles_apprises']}  -> effacées")
        print(f"  corrections        : {stats['corrections']}  -> effacées")
    else:
        print(f"  règles apprises    : {stats['regles_apprises']}  -> CONSERVÉES "
              f"(--tout pour les effacer)")
    print("  relevés CSV        : data/incoming/*         -> jamais touchés")

    if not args.oui:
        reponse = input("\n  Confirmer ? Tape OUI en majuscules : ").strip()
        if reponse != "OUI":
            print("  Annulé, rien n'a été modifié.")
            return 1

    # Copie de secours : une seule, ecrasee a chaque reinitialisation, pour
    # pouvoir revenir en arriere sans accumuler de copies de donnees bancaires.
    sauvegarde = None
    if chemin_db.exists():
        sauvegarde = chemin_db.with_name(chemin_db.name + ".avant-reinitialisation")
        shutil.copy2(chemin_db, sauvegarde)

    conn = stockage.connexion(chemin_db)
    try:
        compte = stockage.vider(conn, tout=args.tout)
    finally:
        conn.close()

    # Uniquement les fichiers de CETTE base : ceux d'une autre restent intacts.
    a_effacer = [f for f in dossier.glob("rapport_*") if f.is_file()]
    if modele and modele.exists():
        a_effacer.append(modele)

    rapports, modeles, bloques = [], [], []
    for f in a_effacer:
        try:
            f.unlink()
            (modeles if f.suffix == ".joblib" else rapports).append(f)
        except PermissionError:
            bloques.append(f)

    _titre("Base remise à zéro")
    print(f"  {compte['transactions']} opération(s), {compte['imports']} import(s) effacés")
    print(f"  {len(rapports)} fichier(s) de rapport, {len(modeles)} modèle(s) effacés")
    if args.tout:
        print(f"  {compte['regles_apprises']} règle(s) apprise(s), "
              f"{compte['corrections']} correction(s) effacées")
    if bloques:
        print(f"\n  {len(bloques)} fichier(s) verrouille(s), non effaces "
              f"(ouverts ailleurs, dans un navigateur par exemple) :")
        for f in bloques:
            print(f"    {f}")
        print("  Sans gravite : ils seront regeneres ou ecrases au prochain bilan.")
    if sauvegarde:
        print(f"\n  Copie de secours : {sauvegarde}")
        print("  Pour revenir en arrière : remplace budgetbot.db par cette copie.")
    return 0


# ---------------------------------------------------------------------------
# service / ouvrir / arreter : fonctionnement sans fenetre
# ---------------------------------------------------------------------------
def _options_globales(args) -> list[str]:
    """--config / --regles / --db a transmettre au service lance en arriere-plan."""
    options = []
    for nom in ("config", "regles", "db"):
        valeur = getattr(args, nom, None)
        if valeur:
            options += [f"--{nom}", str(Path(valeur).resolve())]
    return options


def _signaler(titre: str, texte: str, erreur: bool = False) -> None:
    """Console si elle existe, boite de dialogue sinon (lance par un raccourci)."""
    from . import arriere_plan, systeme
    if systeme.sans_console():
        arriere_plan.boite_message(titre, texte, erreur)
    else:
        print(f"\n  {titre} : {texte}\n", file=sys.stderr if erreur else sys.stdout)


def cmd_service(args) -> int:
    """Serveur sans fenetre ni navigateur, pour le demarrage de session Windows."""
    import logging
    from . import arriere_plan, web

    journal = (Path(args.db).resolve().parent / "logs" / "budgetbot.log"
               if getattr(args, "db", None) else arriere_plan.JOURNAL)
    arriere_plan.configurer_journal(journal)
    print("Demarrage du service BudgetBot")

    try:
        config = _charger(args)
    except ErreurConfig as exc:
        print(f"Configuration invalide : {exc}", file=sys.stderr)
        arriere_plan.boite_message(
            "BudgetBot n'a pas pu démarrer",
            f"Configuration invalide :\n\n{exc}\n\nJournal : {journal}", erreur=True)
        return 2

    try:
        # Si BudgetBot tourne deja, lancer() le constate et rend la main :
        # le service se termine alors sans rien faire.
        web.lancer(config, _db(args), ouvrir=False)
    except Exception:
        logging.getLogger("budgetbot.erreurs").exception("Arret inattendu du service")
        return 1
    return 0


def cmd_ouvrir(args) -> int:
    """Ouvre l'interface ; demarre le service en arriere-plan s'il ne tourne pas."""
    import webbrowser
    from . import arriere_plan, web

    try:
        config = _charger(args)
    except ErreurConfig as exc:
        _signaler("Configuration invalide", str(exc), erreur=True)
        return 2

    host = config.web.get("host", "127.0.0.1")
    port = int(config.web.get("port", 8765))
    url = f"http://{host}:{port}/"

    if web.port_occupe(host, port):
        pid = arriere_plan.pid_ecoutant(port)
        if pid and not arriere_plan.est_budgetbot(pid):
            _signaler("BudgetBot",
                      f"Le port {port} est utilisé par un autre programme "
                      f"(processus {pid}). Change web.port dans config.yaml.",
                      erreur=True)
            return 1
    else:
        arriere_plan.demarrer_detache(_options_globales(args))
        if not arriere_plan.attendre(lambda: web.port_occupe(host, port), delai=45):
            journal = (Path(args.db).resolve().parent / "logs" / "budgetbot.log"
                       if getattr(args, "db", None) else arriere_plan.JOURNAL)
            _signaler("BudgetBot n'a pas démarré",
                      f"Le serveur ne répond pas après 45 secondes.\n\n"
                      f"Journal : {journal}", erreur=True)
            return 1

    if not args.sans_navigateur:
        webbrowser.open(url)
    else:
        print(f"  BudgetBot disponible : {url}")
    return 0


def cmd_arreter(args) -> int:
    from . import arriere_plan

    try:
        config = _charger(args)
    except ErreurConfig as exc:
        _signaler("Configuration invalide", str(exc), erreur=True)
        return 2
    ok, message = arriere_plan.arreter(int(config.web.get("port", 8765)))
    _signaler("BudgetBot", message, erreur=not ok)
    return 0 if ok else 1


# ---------------------------------------------------------------------------
# profil : plusieurs personnes sur la meme machine
# ---------------------------------------------------------------------------
def _afficher_profil(profil, detaille: bool = False) -> None:
    from . import arriere_plan

    etat = "en marche" if arriere_plan.pid_ecoutant(profil.port_web) else "arrêté"
    print(f"\n  {profil.nom}  [{profil.cle}]   {etat}")
    print(f"    interface      : {profil.url_locale}")
    if profil.acces_distant:
        qui = ", ".join(profil.utilisateurs) or "TOUT utilisateur du tailnet (!)"
        print(f"    accès Tailscale : port {profil.port_tailscale} "
              f"-> local {profil.port_distant}")
        if detaille:
            adresse = profils.adresse_tailnet(profil)
            if adresse:
                print(f"    adresse         : {adresse}")
        print(f"    autorisé        : {qui}")
    else:
        print("    accès Tailscale : désactivé (cette machine uniquement)")
    if detaille:
        print(f"    base            : {profil.chemin_db}")
        print(f"    configuration   : {profil.chemin_config}")
        print(f"    journal         : {profil.chemin_journal}")
        if not profil.principal:
            print(f"    commandes       : python -m budgetbot --profil "
                  f"{profil.cle} <commande>")


def cmd_profil(args) -> int:
    """Lister, creer ou mettre de cote un profil."""
    action = (args.action or "lister").lower()

    if action == "lister":
        _titre("Profils BudgetBot")
        for profil in profils.lister():
            _afficher_profil(profil, detaille=args.detail)
        problemes = profils.collisions_de_ports()
        if problemes:
            print("\n  /!\\ Conflit de ports : un seul profil pourra démarrer.")
            for souci in problemes:
                print(f"    - {souci}")
        print("\n  Créer un profil : python -m budgetbot profil creer \"Prénom\" "
              "--tailscale login@github\n")
        return 0

    if action == "creer":
        if not args.nom:
            print("\n  Il faut un nom : python -m budgetbot profil creer \"Marie\"\n",
                  file=sys.stderr)
            return 2
        profil = profils.creer(args.nom, args.tailscale)
        _titre(f"Profil « {profil.nom} » créé")
        print(f"  dossier          : {profil.dossier}")
        print(f"  base (vide)      : {profil.chemin_db}")
        print(f"  interface        : {profil.url_locale}")
        from . import systeme
        python = (r".venv\Scripts\python.exe" if systeme.WINDOWS else ".venv/bin/python")
        outil = (r"outils\creer_raccourcis.py" if systeme.WINDOWS
                 else "outils/creer_raccourcis.py")
        print(f"\n  Démarrer ce profil :")
        print(f"    {python} -m budgetbot --profil {profil.cle} ouvrir")
        print(f"\n  Démarrage automatique à l'ouverture de ta session :")
        print(f"    {python} {outil} --profil {profil.cle} --demarrage")
        if profil.acces_distant:
            print(f"\n  Publier sur ton tailnet (une seule fois) :")
            print(f"    {profil.commande_tailscale()}")
            adresse = (profils.adresse_tailnet(profil)
                       or f"https://<nom-de-cette-machine>.<ton-tailnet>.ts.net:"
                          f"{profil.port_tailscale}/")
            print(f"\n  Adresse à donner à {profil.nom} : {adresse}")
            print(f"  Seule l'identité {', '.join(profil.utilisateurs)} y aura accès.")
        else:
            print("\n  Accès distant désactivé (aucune identité Tailscale fournie).")
            print("  Pour l'activer, renseigne acces_distant dans :")
            print(f"    {profil.chemin_config}")
        print()
        return 0

    if action == "supprimer":
        if not args.nom:
            print("\n  Il faut la clé du profil : python -m budgetbot profil "
                  "supprimer marie --confirmer\n", file=sys.stderr)
            return 2
        profil = profils.trouver(args.nom)
        if not args.confirmer:
            print(f"\n  Le profil « {profil.nom} » et SES TRANSACTIONS seraient "
                  f"mis de côté :")
            print(f"    {profil.dossier}")
            print("\n  Rien n'a été fait. Ajoute --confirmer pour procéder.\n")
            return 1
        destination = profils.supprimer(profil.cle)
        print(f"\n  Profil mis de côté : {destination}")
        print("  Rien n'est effacé : supprime ce dossier à la main quand tu "
              "es sûr.\n")
        return 0

    print(f"\n  Action inconnue : {action}\n", file=sys.stderr)
    return 2


# ---------------------------------------------------------------------------
# mobile : acces depuis le telephone, via Tailscale
# ---------------------------------------------------------------------------
def _demander(question: str) -> str:
    try:
        return input(question).strip().lower()
    except EOFError:
        return ""


def _redemarrer_service(args, config) -> bool:
    """Le port distant ne s'ouvre qu'au demarrage : arreter puis relancer."""
    from . import arriere_plan, web

    host = config.web.get("host", "127.0.0.1")
    port = int(config.web.get("port", 8765))
    if web.port_occupe(host, port):
        ok, message = arriere_plan.arreter(port)
        if not ok:
            print(f"  {message}")
            return False
    arriere_plan.demarrer_detache(_options_globales(args))
    ports = [port]
    if config.acces_distant.get("actif"):
        ports.append(int(config.acces_distant.get("port", 8766)))
    return arriere_plan.attendre(lambda: all(web.port_occupe(host, p) for p in ports),
                                 delai=45)


def _tester_adresse(adresse: str) -> tuple[bool, str]:
    """Ouvre l'adresse depuis cet ordinateur, comme le ferait le telephone.

    Le tout premier acces cree le certificat HTTPS : cela peut prendre une
    minute, d'ou les essais repetes.
    """
    import urllib.error
    import urllib.request

    dernier = ""
    for _ in range(4):
        try:
            with urllib.request.urlopen(adresse, timeout=30) as reponse:
                return reponse.status == 200, f"HTTP {reponse.status}"
        except urllib.error.HTTPError as exc:
            return False, f"HTTP {exc.code}"
        except OSError as exc:
            dernier = str(exc)
    return False, dernier


def cmd_mobile(args) -> int:
    """Acces depuis le telephone (Tailscale) : etat, activation, desactivation."""
    import webbrowser
    from . import acces_mobile

    config = _charger(args)
    etat = acces_mobile.etat(config)
    page_mobile = (f"http://{config.web.get('host', '127.0.0.1')}:"
                   f"{int(config.web.get('port', 8765))}/mobile")
    action = args.action
    interactif = action is None

    _titre("Accès depuis ton téléphone")
    if etat.operationnel:
        print(f"  Actif. Adresse : {etat.adresse}")
        print(f"  Autorisé       : {', '.join(etat.autorises)}")
    else:
        print("  Pour l'instant, BudgetBot ne s'ouvre que sur cet ordinateur.")
        print("  Il faut Tailscale (gratuit), sur cet ordinateur ET sur ton téléphone,")
        print("  connectés avec le même compte.")
        print(f"    Tailscale installé sur cet ordinateur : {'oui' if etat.installe else 'non'}")
        if etat.installe:
            print(f"    Tailscale connecté           : {'oui' if etat.connecte else 'non'}")

    if action is None:                                  # mode interactif
        if etat.operationnel:
            reponse = _demander("\n  Entrée : afficher le code à scanner.  "
                                "d puis Entrée : DÉSACTIVER l'accès mobile. ")
            action = "desactiver" if reponse in ("d", "desactiver") else "afficher"
        else:
            reponse = _demander("\n  Activer l'accès depuis ton téléphone ? "
                                "Tape o puis Entrée (n pour annuler) : ")
            if reponse not in ("o", "oui", "y", "yes"):
                print("  Rien n'a été modifié.")
                return 0
            action = "activer"

    if action == "etat":
        return 0

    if action == "afficher":
        if not etat.operationnel:
            print("\n  L'accès mobile n'est pas activé.")
            return 1
        if not args.sans_navigateur:
            webbrowser.open(page_mobile)
        print(f"\n  Code à scanner : {page_mobile}")
        return 0

    if action == "activer":
        try:
            etat = acces_mobile.activer(config, simulation=args.simulation)
        except acces_mobile.ErreurAcces as exc:
            print(f"\n  {exc}")
            if exc.lien:
                print(f"  {exc.lien}")
                if not args.sans_navigateur and not args.simulation:
                    webbrowser.open(exc.lien)
            return 1
        if args.simulation:
            print("\n  Simulation : rien n'a été modifié. Ce qui serait fait :")
            print(f"    autoriser         : {', '.join(etat.autorises)}")
            print(f"    publier           : tailscale serve --bg "
                  f"--https={etat.port_https} http://127.0.0.1:{etat.port_local}")
            print(f"    adresse           : {etat.adresse}")
            return 0
        print("\n  Configuration et publication faites. Redémarrage de BudgetBot...")
        if not _redemarrer_service(args, _charger(args)):
            print("  BudgetBot n'a pas redémarré. Lance « Lancer BudgetBot » pour voir "
                  "le message d'erreur.")
            return 1
        ok, detail = _tester_adresse(etat.adresse)
        print(f"\n  Adresse sur ton téléphone : {etat.adresse}")
        if ok:
            print("  Vérifiée depuis cet ordinateur : BudgetBot répond.")
        else:
            print(f"  Vérification depuis cet ordinateur sans succès ({detail}).")
            print("  Essaie quand même depuis ton téléphone : le premier accès peut "
                  "prendre une minute.")
        config = _charger(args)
        if interactif and not config.copie_hors_ligne:
            print("\n  Copie hors ligne : ton téléphone peut garder les dernières pages")
            print("  consultées (tableau de bord, catégories, bilans, comparaisons) pour")
            print("  te les montrer")
            print("  quand cet ordinateur est éteint. Toute personne qui déverrouille ton téléphone")
            print("  pourra les voir. Modifiable ensuite dans Réglages.")
            reponse = _demander("  Activer la copie hors ligne ? Tape o puis Entrée "
                                "(n pour non) : ")
            if reponse in ("o", "oui", "y", "yes"):
                from . import reglages
                reglages.modifier_mobile(config, True)
                print("  Copie hors ligne activée.")
            else:
                print("  Pas de copie : le téléphone n'affiche rien quand l'ordinateur est éteint.")
        if not args.sans_navigateur:
            webbrowser.open(page_mobile)
            print("  Le code à scanner s'ouvre dans ton navigateur.")
        return 0

    if action == "desactiver":
        try:
            acces_mobile.desactiver(config)
        except acces_mobile.ErreurAcces as exc:
            print(f"\n  {exc}")
            return 1
        _redemarrer_service(args, _charger(args))
        print("\n  Accès mobile désactivé : BudgetBot ne s'ouvre plus que sur cet ordinateur.")
        return 0

    print(f"\n  Action inconnue : {action}", file=sys.stderr)
    return 2


# ---------------------------------------------------------------------------
# sauvegarder / restaurer : changer d'ordinateur
# ---------------------------------------------------------------------------
def cmd_sauvegarder(args) -> int:
    from . import sauvegarde

    config = _charger(args)
    conn = stockage.connexion(_db(args))
    try:
        destination = Path(args.sortie) if args.sortie else (
            sauvegarde.dossier_sauvegardes(stockage.chemin_base(conn))
            / sauvegarde.nom_fichier())
        if destination.is_dir():
            destination = destination / sauvegarde.nom_fichier()
        contenu = sauvegarde.creer(conn, config, destination)
    finally:
        conn.close()
    _titre("Sauvegarde faite")
    print(f"  fichier : {destination.resolve()}")
    print(f"  contenu : {contenu.resume()}")
    print("\n  Elle contient toutes tes opérations : garde-la sur une clé USB ou un")
    print("  disque externe, jamais sur un service en ligne.\n")
    return 0


def cmd_restaurer(args) -> int:
    from . import sauvegarde

    config = _charger(args)
    conn = stockage.connexion(_db(args))
    try:
        contenu, avertissements = sauvegarde.restaurer(Path(args.fichier), conn, config,
                                                       remplacer=args.remplacer)
    except sauvegarde.ErreurSauvegarde as exc:
        print(f"\n  {exc}\n", file=sys.stderr)
        if "Remplacer" in str(exc):
            print("  Ajoute --remplacer pour confirmer.\n", file=sys.stderr)
        return 1
    finally:
        conn.close()
    _titre("Sauvegarde restaurée")
    print(f"  {contenu.resume()}")
    for avertissement in avertissements:
        print(f"  {avertissement}")
    print("\n  L'accès depuis le téléphone dépend de l'ordinateur : s'il te sert,")
    print("  réactive-le avec « Acces mobile » (python -m budgetbot mobile).\n")
    return 0


# ---------------------------------------------------------------------------
# web
# ---------------------------------------------------------------------------
def cmd_web(args) -> int:
    config = _charger(args)
    from . import web
    web.lancer(config, _db(args), ouvrir=not args.sans_navigateur)
    return 0


# ---------------------------------------------------------------------------
def construire_parseur() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m budgetbot",
        description="BudgetBot — catégorisation de dépenses et suivi de budget, "
                    "100 %% local.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Flux type :\n"
               "  python -m budgetbot demo\n"
               "  python -m budgetbot importer data/incoming/exemple_releve.csv\n"
               "  python -m budgetbot valider\n"
               "  python -m budgetbot rapport --ouvrir\n")

    p.add_argument("--config", help="chemin d'un config.yaml alternatif")
    p.add_argument("--regles", help="chemin d'un rules.yaml alternatif")
    p.add_argument("--db", help="chemin d'une base SQLite alternative")
    p.add_argument("--profil",
                   help="travailler sur le profil d'une autre personne "
                        "(voir : python -m budgetbot profil)")

    sous = p.add_subparsers(dest="commande", required=True)

    s = sous.add_parser("importer", help="lire un relevé CSV et le catégoriser")
    s.add_argument("fichier", help="chemin du relevé CSV")
    s.add_argument("--compte", help="nom du compte (défaut : config.yaml)")
    s.add_argument("--simulation", action="store_true",
                   help="tout analyser sans rien écrire en base")
    s.add_argument("--forcer", action="store_true",
                   help="réimporter un fichier déjà vu sans avertissement")
    s.set_defaults(fonction=cmd_importer)

    s = sous.add_parser("valider", help="ouvrir l'interface locale de validation")
    s.add_argument("--sans-navigateur", action="store_true",
                   help="ne pas ouvrir le navigateur automatiquement")
    s.add_argument("--forcer", action="store_true",
                   help="ouvrir l'interface même sans opération en attente")
    s.set_defaults(fonction=cmd_valider)

    s = sous.add_parser("rapport", help="générer le rapport mensuel")
    s.add_argument("--mois", "--periode", dest="mois",
                   help="AAAA-MM, AAAA (une année) ou tout (depuis le début) ; "
                        "défaut : le mois le plus récent")
    s.add_argument("--format", choices=("html", "md", "les-deux"),
                   default="les-deux")
    s.add_argument("--anonymiser", action="store_true",
                   help="masquer les libellés (rapport destiné à être partagé)")
    s.add_argument("--ouvrir", action="store_true",
                   help="ouvrir le rapport HTML dans le navigateur")
    s.add_argument("--forcer", action="store_true",
                   help="ne pas avertir si des opérations ne sont pas validées")
    s.set_defaults(fonction=cmd_rapport)

    s = sous.add_parser("etat", help="résumé de la base et des budgets")
    s.add_argument("--mois", help="AAAA-MM (défaut : le mois le plus récent)")
    s.add_argument("--reentrainer", action="store_true",
                   help="réentraîner le classifieur de secours")
    s.set_defaults(fonction=cmd_etat)

    s = sous.add_parser("regles", help="consulter et modifier les règles apprises")
    s.add_argument("--ajouter", metavar="MOTIF=CATEGORIE",
                   help="ajouter une règle « contient », ex. SNCF=transport")
    s.add_argument("--oublier", type=int, metavar="ID",
                   help="supprimer une règle apprise par son identifiant")
    s.set_defaults(fonction=cmd_regles)

    s = sous.add_parser("demo", help="générer un relevé d'exemple synthétique")
    s.add_argument("--sortie", help="chemin du CSV à écrire")
    s.add_argument("--mois", type=int, default=4, help="nombre de mois à générer")
    s.set_defaults(fonction=cmd_demo)

    s = sous.add_parser("reinitialiser",
                        help="vider la base (operations, rapports, modele)")
    s.add_argument("--tout", action="store_true",
                   help="effacer aussi les regles apprises et les corrections")
    s.add_argument("--oui", action="store_true",
                   help="ne pas demander de confirmation")
    s.set_defaults(fonction=cmd_reinitialiser)

    s = sous.add_parser("sauvegarder",
                        help="tout mettre dans un fichier, pour changer d'ordinateur")
    s.add_argument("--sortie", help="fichier .zip ou dossier (défaut : data/sauvegardes)")
    s.set_defaults(fonction=cmd_sauvegarder)

    s = sous.add_parser("restaurer", help="reprendre une sauvegarde (autre ordinateur)")
    s.add_argument("fichier", help="fichier budgetbot-sauvegarde-....zip")
    s.add_argument("--remplacer", action="store_true",
                   help="remplacer les opérations déjà présentes ici")
    s.set_defaults(fonction=cmd_restaurer)

    s = sous.add_parser("service",
                        help="serveur sans fenetre (demarrage de session)")
    s.set_defaults(fonction=cmd_service)

    s = sous.add_parser("ouvrir",
                        help="ouvrir l'interface, en demarrant le service si besoin")
    s.add_argument("--sans-navigateur", action="store_true",
                   help="demarrer si besoin, sans ouvrir d'onglet")
    s.set_defaults(fonction=cmd_ouvrir)

    s = sous.add_parser("arreter", help="arreter BudgetBot lance en arriere-plan")
    s.set_defaults(fonction=cmd_arreter)

    s = sous.add_parser("profil",
                        help="plusieurs personnes sur la meme machine")
    s.add_argument("action", nargs="?", default="lister",
                   choices=("lister", "creer", "supprimer"))
    s.add_argument("nom", nargs="?", help="nom (creer) ou cle (supprimer)")
    s.add_argument("--tailscale", action="append", metavar="LOGIN",
                   help="identite Tailscale autorisee (repetable). Sans "
                        "elle, l'acces distant du profil reste desactive.")
    s.add_argument("--detail", action="store_true",
                   help="afficher aussi les chemins de fichiers")
    s.add_argument("--confirmer", action="store_true",
                   help="confirmer la mise de cote d'un profil")
    s.set_defaults(fonction=cmd_profil)

    s = sous.add_parser("mobile",
                        help="acces depuis le telephone, via Tailscale")
    s.add_argument("action", nargs="?",
                   choices=("etat", "activer", "desactiver", "afficher"),
                   help="sans action : questions pas a pas")
    s.add_argument("--simulation", action="store_true",
                   help="activer : tout verifier sans rien modifier")
    s.add_argument("--sans-navigateur", action="store_true",
                   help="ne pas ouvrir la page du code a scanner")
    s.set_defaults(fonction=cmd_mobile)

    s = sous.add_parser("web", help="ouvrir l'interface locale (sans import)")
    s.add_argument("--sans-navigateur", action="store_true")
    s.set_defaults(fonction=cmd_web)

    return p


def main(argv: list[str] | None = None) -> int:
    args = construire_parseur().parse_args(argv)
    try:
        _resoudre_profil(args)
        return args.fonction(args)
    except ErreurProfil as exc:
        print(f"\n  {exc}\n", file=sys.stderr)
        return 2
    except ErreurConfig as exc:
        print(f"\nERREUR de configuration :\n{exc}\n", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\n  Interrompu.")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
