"""Recette end-to-end de BudgetBot, sur une base jetable.

    .venv\\Scripts\\python.exe tests/recette.py

Ne touche jamais data/budgetbot.db : tout se passe dans un dossier temporaire.
Utile apres avoir modifie config/rules.yaml ou config/config.yaml, pour verifier
que la categorisation, les seuils et les rapports tiennent toujours.
"""
import pathlib
import sys, tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from budgetbot import (apprentissage, budget as mod_budget, categorisation,
                       configuration, demo, ingestion, rapport as mod_rapport,
                       stockage)
from budgetbot.normalisation import signature, masquer, normaliser

tmp = Path(tempfile.mkdtemp(prefix="bb_recette_"))
# Nom unique : le modele ML est indexe sur le nom de la base, on ne
# veut pas qu'une execution precedente teinte celle-ci.
db = tmp / f"recette_{tmp.name}.db"
csv1 = tmp / "releve_a.csv"

ok = lambda c, m: print(("  OK   " if c else "  ECHEC") + f"  {m}")
echecs = []
def verifier(cond, msg):
    ok(cond, msg)
    if not cond:
        echecs.append(msg)

import shutil as _shutil
_dossier_cfg = tmp / "config"
_dossier_cfg.mkdir()
_shutil.copy(configuration.DOSSIER_CONFIG / "config.yaml", _dossier_cfg / "config.yaml")
_shutil.copy(configuration.DOSSIER_CONFIG / "rules.yaml", _dossier_cfg / "rules.yaml")
cfg = configuration.charger(_dossier_cfg / "config.yaml", _dossier_cfg / "rules.yaml")
demo.generer_csv(csv1, nb_mois=4, config=cfg)

print("\n=== 1. Normalisation ===")
cas = [
    ("CB CARREFOUR MARKET 12/03 CARTE 4979", "CARREFOUR MARKET"),
    ("PAIEMENT CB SNCF CONNECT 01/06 CARTE 8804", "SNCF CONNECT"),
    ("VIR SEPA RECU SALAIRE ACME SAS", "SALAIRE ACME SAS"),
    ("PRLV SEPA NETFLIX.COM 12345678", "NETFLIX.COM"),
    ("RETRAIT DAB LA DEFENSE 04/07", "LA DEFENSE"),
]
for brut, attendu in cas:
    s = signature(brut)
    verifier(s == attendu, f"signature({brut[:34]!r:<36}) = {s!r} (attendu {attendu!r})")

# Deux dates differentes, meme commercant -> meme signature (cle de l'apprentissage)
a = signature("CB LIDL 4412 03/06 CARTE 1111")
b = signature("CB LIDL 4412 27/08 CARTE 9999")
verifier(a == b and a, f"meme commercant, dates differentes -> meme signature ({a!r})")
verifier("CARREFOUR" not in masquer("CB CARREFOUR MARKET PARIS"),
         "masquer() ne laisse pas fuiter le nom complet")

print("\n=== 2. Parsing des montants ===")
for brut, attendu in [("1 234,56", 1234.56), ("-12,50", -12.5), ("1,234.56", 1234.56),
                      ("(89.10)", -89.10), ("12.34 EUR", 12.34), ("1.234.567", 1234567.0),
                      ("", None), ("  ", None), ("abc", None), ("-", None)]:
    got = ingestion.parser_montant(brut)
    verifier(got == attendu, f"parser_montant({brut!r:<12}) = {got!r} (attendu {attendu!r})")

print()
print("=== 2b. Format neobanque (Revolut) ===")
# Colonnes Type/State/Fee/Currency : rien de tout cela n'existe dans un releve
# bancaire francais classique, et chacune est un piege distinct.
CSV_REVOLUT = """Type,Product,Started Date,Completed Date,Description,Amount,Fee,Currency,State,Balance
CARD_PAYMENT,Current,2026-09-01 08:12:03,2026-09-02 03:00:00,Carrefour,-23.45,0.00,EUR,COMPLETED,1476.55
TOPUP,Current,2026-09-02 09:00:00,2026-09-02 09:00:01,Payment from Acme,2480.00,0.00,EUR,COMPLETED,3956.55
ATM,Current,2026-09-05 12:00:00,2026-09-05 12:00:01,Cash withdrawal,-50.00,1.50,EUR,COMPLETED,3886.15
CARD_PAYMENT,Current,2026-09-06 11:00:00,,Paiement en attente,-12.00,0.00,EUR,PENDING,
CARD_PAYMENT,Current,2026-09-07 11:00:00,2026-09-08 03:00:00,Annule marchand,-30.00,0.00,EUR,REVERTED,3856.15
CARD_PAYMENT,Current,2026-09-09 14:00:00,2026-09-10 03:00:00,Refuse,-99.00,0.00,EUR,DECLINED,3856.15
CARD_PAYMENT,Current,2026-09-11 09:30:00,2026-09-12 03:00:00,Netflix,-13.49,0.00,EUR,COMPLETED,3742.31
"""

CSV_MULTI = """Type,Started Date,Description,Amount,Fee,Currency,State
CARD_PAYMENT,2026-09-01 08:00:00,Achat Paris,-20.00,0.00,EUR,COMPLETED
CARD_PAYMENT,2026-09-02 08:00:00,Achat New York,-30.00,0.00,USD,COMPLETED
"""

revolut = tmp / "revolut.csv"
revolut.write_text(CSV_REVOLUT, encoding="utf-8")

lignes_rev, det_rev, _ = ingestion.lire_releve(revolut, cfg)
par_libelle = {l["libelle"]: l for l in lignes_rev}

verifier(det_rev.colonnes_detectees.get("date") == "Started Date",
         f"date prise sur 'Started Date' ({det_rev.colonnes_detectees.get('date')})")
verifier(det_rev.colonnes_detectees.get("montant") == "Amount", "montant sur 'Amount'")

# La colonne Type ne doit PAS servir de sens : elle inverserait des signes.
verifier("sens" not in det_rev.colonnes_detectees,
         "colonne 'Type' ecartee du role sens (valeurs CARD_PAYMENT, pas D/C)")
verifier(par_libelle["Carrefour"]["montant"] == -23.45,
         f"depense negative preservee ({par_libelle['Carrefour']['montant']})")
verifier(par_libelle["Payment from Acme"]["montant"] == 2480.00,
         "entree d'argent positive preservee")

# Les operations sans mouvement reel ne sont pas des depenses.
for absent in ("Paiement en attente", "Annule marchand", "Refuse"):
    verifier(absent not in par_libelle, f"ligne {absent!r} ecartee (etat non abouti)")
verifier(len(lignes_rev) == 4, f"4 transactions retenues sur 7 ({len(lignes_rev)})")

# Les frais sortent du compte comme le reste.
verifier(par_libelle["Cash withdrawal"]["montant"] == -51.50,
         f"frais ajoutes au retrait : {par_libelle['Cash withdrawal']['montant']} "
         f"(50,00 + 1,50 de frais)")

# Et la categorisation suit, malgre des libelles anglais.
_conn_rev = stockage.connexion(":memory:")
lignes_rev, _ = categorisation.categoriser_lot(lignes_rev, cfg, _conn_rev)
_conn_rev.close()
cats = {l["libelle"]: l["categorie"] for l in lignes_rev}
verifier(cats["Carrefour"] == "alimentation", f"Carrefour -> {cats['Carrefour']}")
verifier(cats["Netflix"] == "abonnements", f"Netflix -> {cats['Netflix']}")
verifier(cats["Cash withdrawal"] == "divers",
         f"Cash withdrawal -> {cats['Cash withdrawal']} (mot-cle anglais)")

# Multi-devises : on refuse d'additionner des monnaies differentes.
melange = tmp / "multi_devise.csv"
melange.write_text(CSV_MULTI, encoding="utf-8")
lignes_mix, det_mix, _ = ingestion.lire_releve(melange, cfg)
verifier(len(lignes_mix) == 1 and lignes_mix[0]["libelle"] == "Achat Paris",
         f"seules les lignes en {cfg.devise} sont retenues ({len(lignes_mix)})")
verifier(any("devise" in a.lower() for a in det_mix.avertissements),
         "le melange de devises est signale")

print()
print("=== 2c. Format Boursobank (deux colonnes 'Solde', deux dates) ===")
# Piege double : "Date Valeur" est une date que l'on n'utilise pas, et une date
# depouillee de ses slashs est un nombre valide (02/03/2026 -> 2032026). Et les
# deux colonnes s'appellent "Solde" : l'une est le montant, l'autre le cumul.
CSV_BOURSO = """Date Opération;Date Valeur;Libellé;Libellé Suggéré;Catégorie;Catégorie Parente;Solde;Commentaire;Numéro Compte;Libellé Compte;Solde;Pointage
02/03/2026;02/03/2026;CARTE 28/02/26 CARREFOUR MARKET CB*4979;CARREFOUR MARKET;Alimentation;Vie quotidienne;-42,17;;00040123456;BOURSORAMA BANQUE;1457,83;
05/03/2026;05/03/2026;VIR SEPA EMIS LOYER MARS;LOYER;Logement;Logement;-648,00;;00040123456;BOURSORAMA BANQUE;809,83;
05/03/2026;05/03/2026;PRLV SEPA NETFLIX.COM;NETFLIX;Abonnements;Loisirs;-13,49;;00040123456;BOURSORAMA BANQUE;796,34;
10/03/2026;10/03/2026;VIR SEPA RECU SALAIRE ACME SAS;SALAIRE;Revenus;Revenus;2480,00;;00040123456;BOURSORAMA BANQUE;3276,34;
12/03/2026;12/03/2026;CARTE 11/03/26 SNCF CONNECT CB*4979;SNCF;Transport;Transport;-72,40;;00040123456;BOURSORAMA BANQUE;3203,94;
15/03/2026;15/03/2026;RETRAIT DAB 14/03/26 PARIS 11;RETRAIT;Retrait;Divers;-60,00;;00040123456;BOURSORAMA BANQUE;3143,94;
"""

CSV_AMBIGU = """Date;Libelle;Colonne X;Colonne Y
01/03/2026;ACHAT UN;-10,00;5,00
02/03/2026;ACHAT DEUX;-20,00;7,00
03/03/2026;ACHAT TROIS;-30,00;9,00
04/03/2026;ACHAT QUATRE;-40,00;11,00
"""

bourso = tmp / "bourso.csv"
bourso.write_text(CSV_BOURSO, encoding="utf-8")
lignes_b, det_b, _ = ingestion.lire_releve(bourso, cfg)
par_lib_b = {l["libelle"]: l["montant"] for l in lignes_b}

verifier(det_b.colonnes_detectees.get("date") == "Date Opération",
         f"date = 'Date Opération' ({det_b.colonnes_detectees.get('date')})")
verifier("Date Valeur" not in det_b.colonnes_detectees.values(),
         "'Date Valeur' jamais prise pour un montant")
verifier(det_b.colonnes_detectees.get("montant") == "Solde",
         f"montant = premiere colonne 'Solde' ({det_b.colonnes_detectees.get('montant')})")
verifier(any("solde courant" in a for a in det_b.avertissements),
         "seconde 'Solde' identifiee comme solde courant")
verifier(len(lignes_b) == 6, f"6 transactions ({len(lignes_b)})")
verifier(par_lib_b.get("CARTE 28/02/26 CARREFOUR MARKET CB*4979") == -42.17,
         "Carrefour -42,17")
verifier(par_lib_b.get("VIR SEPA RECU SALAIRE ACME SAS") == 2480.00, "salaire +2480,00")
verifier(all(abs(m) < 10000 for m in par_lib_b.values()),
         "aucun montant aberrant (le bug donnait -2 031 983 EUR)")

# Meme releve trie du plus recent au plus ancien, comme l'export Boursobank :
# la relation de cumul s'inverse, la detection doit tenir quand meme.
entete_b, *corps_b = CSV_BOURSO.strip().splitlines()
bourso_desc = tmp / "bourso_decroissant.csv"
bourso_desc.write_text("\n".join([entete_b] + corps_b[::-1]) + "\n", encoding="utf-8")
lignes_bd, det_bd, _ = ingestion.lire_releve(bourso_desc, cfg)
verifier(det_bd.colonnes_detectees.get("montant") == "Solde",
         f"tri decroissant : montant toujours sur 'Solde' "
         f"({det_bd.colonnes_detectees.get('montant')})")
verifier(sorted(l["montant"] for l in lignes_bd) == sorted(par_lib_b.values()),
         "tri decroissant : memes montants qu'en ordre chronologique")

# Structure reelle d'un export Boursobank : solde de FIN DE JOURNEE (commun a
# toutes les operations du jour), tri decroissant, dates ISO, montant a
# virgule et solde a point. Le cumul ligne a ligne echoue par construction ;
# seul le cumul journalier permet d'identifier les colonnes.
CSV_BOURSO_JOUR = """Date Opération;Date Valeur;Libellé;Libellé Suggéré;Catégorie;Catégorie Parente;Solde;Commentaire;Numéro Compte;Libellé Compte;Solde;Pointage
2026-03-15;2026-03-15;RETRAIT DAB PARIS 11;RETRAIT;Retrait;Divers;-60,00;;00040123456;COMPTE;2628.34;
2026-03-12;2026-03-12;CARTE SNCF CONNECT;SNCF;Transport;Transport;-72,40;;00040123456;COMPTE;2688.34;
2026-03-12;2026-03-12;CARTE BOULANGERIE;BOULANGERIE;Alimentation;Vie quotidienne;-5,60;;00040123456;COMPTE;2688.34;
2026-03-10;2026-03-10;VIR SEPA RECU SALAIRE ACME SAS;SALAIRE;Revenus;Revenus;2 480,00;;00040123456;COMPTE;2766.34;
2026-03-05;2026-03-05;VIR SEPA EMIS LOYER MARS;LOYER;Logement;Logement;-648,00;;00040123456;COMPTE;286.34;
2026-03-05;2026-03-05;PRLV SEPA NETFLIX.COM;NETFLIX;Abonnements;Loisirs;-13,49;;00040123456;COMPTE;286.34;
2026-03-02;2026-03-02;CARTE CARREFOUR MARKET;CARREFOUR MARKET;Alimentation;Vie quotidienne;-42,17;;00040123456;COMPTE;947.83;
2026-03-02;2026-03-02;CARTE PHARMACIE;PHARMACIE;Sante;Sante;-10,00;;00040123456;COMPTE;947.83;
"""
bourso_jour = tmp / "bourso_fin_de_journee.csv"
bourso_jour.write_text(CSV_BOURSO_JOUR, encoding="utf-8")
lignes_bj, det_bj, _ = ingestion.lire_releve(bourso_jour, cfg)
verifier(det_bj.colonnes_detectees.get("montant") == "Solde",
         f"solde fin de journee : montant sur 'Solde' "
         f"({det_bj.colonnes_detectees.get('montant')})")
verifier(any("fin de journee" in a for a in det_bj.avertissements),
         "solde de fin de journee identifie comme tel")
verifier(len(lignes_bj) == 8, f"8 operations lues ({len(lignes_bj)})")
verifier(round(sum(l["montant"] for l in lignes_bj), 2) == 1628.34,
         f"somme des montants = 1628,34 ({round(sum(l['montant'] for l in lignes_bj), 2)})")
verifier(all(abs(l["montant"]) < 3000 for l in lignes_bj),
         "aucun solde pris pour un montant")

# Ambiguite reelle : deux colonnes numeriques ni debit/credit ni montant/solde.
# On doit s'ARRETER et demander, pas deviner.
ambigu = tmp / "ambigu.csv"
ambigu.write_text(CSV_AMBIGU, encoding="utf-8")
try:
    ingestion.lire_releve(ambigu, cfg)
    verifier(False, "colonnes ambigues : aurait du refuser")
except ingestion.ErreurIngestion as exc:
    verifier("csv_mapping" in str(exc) and "Colonne X" in str(exc),
             "colonnes ambigues -> refus explicite avec les candidates")

print("\n=== 3. Import + dedoublonnage ===")
conn = stockage.connexion(db)
lignes, det, emp = ingestion.lire_releve(csv1, cfg)
lignes, compteur = categorisation.categoriser_lot(lignes, cfg, conn)
imp = stockage.enregistrer_import(conn, csv1.name, emp, len(lignes), "2026-06-01", "2026-09-30")
n1, d1 = stockage.inserer_transactions(conn, lignes, imp)
verifier(n1 == 208 and d1 == 0, f"1er import : {n1} nouvelles, {d1} doublons")

lignes2, det2, emp2 = ingestion.lire_releve(csv1, cfg)
lignes2, _ = categorisation.categoriser_lot(lignes2, cfg, conn)
imp2 = stockage.enregistrer_import(conn, csv1.name, emp2, len(lignes2), "2026-06-01", "2026-09-30")
n2, d2 = stockage.inserer_transactions(conn, lignes2, imp2)
verifier(n2 == 0 and d2 == 208, f"reimport du meme fichier : {n2} nouvelles, {d2} doublons")
verifier(emp == emp2, "empreinte fichier stable")
verifier(stockage.import_deja_vu(conn, emp) is not None, "import deja vu detecte")

print("\n=== 4. Apprentissage sur correction ===")
a_classer = [t for t in stockage.transactions(conn, statut="a_valider")
             if t["categorie"] == "a_classer"]
verifier(len(a_classer) == 8, f"{len(a_classer)} transactions non reconnues (attendu 8)")

cible = [t for t in a_classer if "KALEIDO" in t["libelle"]]
verifier(len(cible) == 4, f"{len(cible)} lignes 'KALEIDO' sur 4 mois")

# On en corrige UNE seule -> les 3 autres doivent suivre par propagation
res = apprentissage.valider_transactions(
    conn, cfg, [{"uid": cible[0]["uid"], "categorie": "loisirs"}], propager=True)
verifier(res.corrigees == 1, f"1 correction enregistree ({res.corrigees})")
verifier(res.regles_creees == 1, f"1 regle apprise creee ({res.regles_creees})")
verifier(res.propagees == 3, f"3 lignes propagees au meme commercant ({res.propagees})")

restantes = [stockage.transaction(conn, t["uid"]) for t in cible[1:]]
verifier(all(t["categorie"] == "loisirs" for t in restantes),
         "les autres lignes KALEIDO sont passees en loisirs")

regles = stockage.regles_apprises(conn)
verifier(any(r["categorie"] == "loisirs" and "KALEIDO" in r["motif"] for r in regles),
         f"regle apprise persistee : {[r['motif'] for r in regles]}")

print("\n=== 5. La regle apprise s'applique au prochain releve ===")
moteur = categorisation.Categoriseur(cfg, conn)
dec = moteur.categoriser("CB STRIPE * KALEIDO STUDIO 14/11 CARTE 2222", -22.0)
verifier(dec.categorie == "loisirs" and dec.source == "appris",
         f"nouveau libelle du meme commercant -> {dec.categorie} via {dec.source}")

dec2 = moteur.categoriser("CB CARREFOUR MARKET 02/11 CARTE 3333", -44.0)
verifier(dec2.categorie == "alimentation" and dec2.source == "regle",
         f"regle de config toujours active -> {dec2.categorie} via {dec2.source}")

dec3 = moteur.categoriser("CB QUELQUE CHOSE DINCONNU", -12.0)
verifier(dec3.categorie == "a_classer",
         f"libelle inconnu -> {dec3.categorie} (source {dec3.source})")

print("\n=== 6. Correction d'une correction ===")
res2 = apprentissage.valider_transactions(
    conn, cfg, [{"uid": cible[0]["uid"], "categorie": "abonnements"}], propager=True)
moteur2 = categorisation.Categoriseur(cfg, conn)
dec4 = moteur2.categoriser("CB STRIPE * KALEIDO STUDIO 14/12 CARTE 4444", -22.0)
verifier(dec4.categorie == "abonnements",
         f"la derniere correction gagne -> {dec4.categorie}")

print("\n=== 7. Budgets et alertes ===")
# On valide tout pour avoir des chiffres definitifs
tous = stockage.transactions(conn, statut="a_valider")
apprentissage.valider_transactions(
    conn, cfg, [{"uid": t["uid"], "categorie": t["categorie"]} for t in tous],
    propager=False)
verifier(stockage.nb_a_valider(conn) == 0, "plus rien en attente apres validation globale")

mois = stockage.mois_disponibles(conn)
verifier(len(mois) == 4, f"{len(mois)} mois en base : {mois}")

syn = mod_budget.analyser_mois(conn, cfg, mois[1])   # un mois complet
verifier(syn.total_revenus > 2000, f"revenus detectes : {syn.total_revenus}")
verifier(syn.total_depenses > 0, f"depenses : {syn.total_depenses}")
verifier(syn.total_epargne == 300.0, f"epargne : {syn.total_epargne} (attendu 300)")
verifier(abs(syn.solde - (syn.total_revenus - syn.total_depenses)) < 0.01,
         "excedent = revenus - depenses (l'epargne n'y entre pas)")
verifier(abs(syn.flux_reel - (syn.solde + syn.apport_epargne + syn.net_virements_internes)) < 0.01,
         "rapprochement : flux reel = excedent + epargne + virements internes")

logement = [l for l in syn.lignes if l.categorie == "logement"][0]
verifier(logement.budget == 900 and logement.realise > 800,
         f"logement : {logement.realise} / {logement.budget} = {logement.ratio:.0%} "
         f"-> {logement.statut}")
verifier(logement.statut in ("warning", "alerte"),
         f"le loyer de 840 sur 900 declenche bien un statut ({logement.statut})")

# Verification arithmetique du seuil, dans les deux sens
for l in syn.lignes:
    if l.budget and l.ratio_projection is None:
        if l.est_objectif:
            # epargne : le budget est un objectif a atteindre
            attendu = ("ok" if l.ratio >= 1.0 else
                       "warning" if l.ratio >= 0.8 else "alerte")
        else:
            attendu = ("alerte" if l.ratio >= 1.0 else
                       "warning" if l.ratio >= 0.8 else "ok")
        verifier(l.statut == attendu,
                 f"seuil {l.categorie}: {l.ratio:.2f} -> {l.statut} (attendu {attendu})")

# L'epargne ne doit JAMAIS etre signalee comme un depassement quand la cible
# est atteinte : c'est le resultat recherche.
ep = [l for l in syn.lignes if l.categorie == "epargne"][0]
verifier(ep.est_objectif, "epargne marquee comme objectif et non comme plafond")
verifier(ep.ratio >= 1.0 and ep.statut == "ok",
         f"epargne a {ep.ratio:.0%} -> statut {ep.statut} (objectif atteint)")
verifier(ep not in syn.alertes(), "epargne a l'objectif n'apparait pas dans les alertes")
verifier("objectif" in mod_budget.mention(ep),
         f"vocabulaire adapte : {mod_budget.mention(ep)!r}")

# Et inversement : une epargne trop faible doit alerter
import copy
ep_faible = copy.copy(ep); ep_faible.ratio = 0.4
verifier(mod_budget._statut(0.4, cfg, est_objectif=True) == "alerte",
         "epargne a 40 % de l'objectif -> alerte")
verifier(mod_budget._statut(0.4, cfg, est_objectif=False) == "ok",
         "depense a 40 % du plafond -> ok")

print(f"\n  Alertes du mois {mois[1]} :")
for l in syn.alertes():
    print("     " + mod_budget.formater_alerte(l, cfg.devise))
verifier(len(syn.alertes()) > 0, "au moins une alerte levee sur le jeu de demo")

print()
print("=== 7b. Projection de fin de mois ===")
m_courant = mod_budget.mois_courant()
if m_courant in mois:
    fixes = mod_budget.charges_fixes(conn, m_courant)
    sigs_fixes = {sig for _, sig in fixes}

    # Une charge mensuelle unique doit etre reconnue comme fixe...
    verifier("LOYER APPARTEMENT" in sigs_fixes, "loyer reconnu comme charge fixe")
    verifier("NETFLIX.COM" in sigs_fixes, "abonnement reconnu comme charge fixe")
    # ...mais surtout PAS un commercant frequente plusieurs fois par mois,
    # sinon ses depenses seraient gelees et la projection sous-estimerait.
    verifier("CARREFOUR MARKET PARIS" not in sigs_fixes,
             "supermarche (6x/mois) NON classe en charge fixe")
    verifier("BOULANGERIE DU COIN" not in sigs_fixes,
             "boulangerie (5x/mois) NON classee en charge fixe")

    syn_c = mod_budget.analyser_mois(conn, cfg, m_courant)
    detail = mod_budget.detail_recurrence(conn, m_courant)

    log = [l for l in syn_c.lignes if l.categorie == "logement"][0]
    verifier(detail["logement"]["variable"] == 0,
             "logement : que des charges fixes ce mois-ci")

    derniere = conn.execute(
        "SELECT MAX(date_op) d FROM transactions WHERE mois=?",
        (m_courant,)).fetchone()["d"]
    verifier(syn_c.jours_ecoules >= int(derniere[8:10]),
             f"denominateur ({syn_c.jours_ecoules} j) couvre les donnees "
             f"(jusqu'au {derniere})")

    # Avant le 7 du mois, budget.py ne projette rien : extrapoler 3 jours sur
    # 31 ne veut rien dire. Les deux cas sont verifies, selon le jour ou la
    # recette tourne -- sans quoi la section plantait du 1er au 6.
    if syn_c.jours_ecoules < mod_budget.JOURS_MINI_PROJECTION:
        verifier(all(l.projection is None and l.ratio_projection is None
                     for l in syn_c.lignes),
                 f"au {syn_c.jours_ecoules}e jour du mois : aucune projection "
                 f"(seuil {mod_budget.JOURS_MINI_PROJECTION} jours)")
    else:
        verifier(abs(log.projection - log.realise) < 0.01,
                 f"loyer NON extrapole : projection {log.projection} = realise {log.realise}")

        ali = [l for l in syn_c.lignes if l.categorie == "alimentation"][0]
        verifier(detail["alimentation"]["variable"] > 0, "courses classees en variable")
        verifier(ali.projection > ali.realise,
                 f"courses extrapolees : {ali.realise} -> {ali.projection}")
        attendu = ali.realise * syn_c.jours_total / syn_c.jours_ecoules
        verifier(abs(ali.projection - attendu) < 0.5,
                 f"extrapolation lineaire correcte ({ali.projection:.2f} vs {attendu:.2f})")
        verifier(all(l.ratio_projection is None or l.ratio_projection < 3.0
                     for l in syn_c.lignes if l.budget),
                 "aucune projection aberrante (> 300 % du budget)")
else:
    print("  (mois courant absent du jeu de demo, section ignoree)")

print("\n=== 8. Tendance ===")
hist = mod_budget.historique(conn, cfg, mois[0], 6)
# On demande 6 mois mais la base n'en couvre que 4 : les 2 mois vides doivent
# etre ABSENTS et non traces a zero (sinon le graphe montre une fausse chute).
verifier(len(hist) == 4, f"historique : {len(hist)} points pour 4 mois en base")
verifier(all(p["nb"] > 0 for p in hist), "aucun mois vide dans la serie")
verifier([p["mois"] for p in hist] == sorted(mois), "serie ordonnee du plus ancien au plus recent")
verifier(hist[-1]["mois"] == mois[0], "dernier point = mois demande")

# Les abreviations de mois doivent rester distinctes (juin vs juillet)
courts = [mod_rapport.MOIS_COURT[i] for i in range(12)]
verifier(len(set(courts)) == 12, f"12 abreviations de mois distinctes ({courts})")
ubereats = [l for l in syn.lignes if l.categorie == "loisirs"][0]
verifier(ubereats.mois_precedent is not None, "comparaison M-1 calculee")

print("\n=== 9. Rapports ===")
chemins = mod_rapport.generer(conn, cfg, mois[1], ("html", "md"))
html = chemins["html"].read_text(encoding="utf-8")
md = chemins["md"].read_text(encoding="utf-8")
verifier(chemins["html"].stat().st_size > 50000, f"HTML genere ({chemins['html'].stat().st_size} o)")
verifier("data:image/png;base64," in html, "graphiques embarques en base64")
verifier(html.count("data:image/png;base64,") == 6, f"3 graphiques x 2 themes ({html.count('data:image/png;base64,')})")
verifier("<table>" in html, "tableau de donnees present (recours accessibilite)")
verifier("http://" not in html.replace("http://www.w3.org", ""), "aucune ressource distante dans le HTML")
verifier("Rapport budg" in md and "| Catégorie |" in md, "Markdown structure")
verifier(chemins["png_budget"].exists(), "PNG budget ecrit pour le Markdown")

# anonymisation : un rapport a transmettre ne livre RIEN des libelles
import re as _re
import html as _html_mod
ch2 = mod_rapport.generer(conn, cfg, mois[1], ("md", "html"), anonymiser=True)
md2 = ch2["md"].read_text(encoding="utf-8")
# Les images base64 contiennent des suites de majuscules aleatoires : hors sujet.
html2 = _re.sub(r"data:image/png;base64,[A-Za-z0-9+/=]+", "",
                ch2["html"].read_text(encoding="utf-8"))
verifier("CARREFOUR MARKET PARIS" not in md2, "rapport anonymise : libelles masques")
grosses2 = mod_budget.plus_grosses_depenses(
    conn, [mois[1]], int(cfg.rapport.get("top_transactions", 8)),
    exclure=tuple(cfg.categories_hors_totaux()))
mots2 = {m for t in grosses2 for m in _re.findall(r"[A-Z]{4,}", signature(t["libelle"]))}
fuites2 = sorted(m for m in mots2 if m in md2 or m in html2)
verifier(grosses2 and mots2 and not fuites2,
         f"aucun mot de libelle dans le rapport anonymise ({len(mots2)} mots verifies)"
         + (f" FUITES : {fuites2}" if fuites2 else ""))
verifier("***" not in md2 and "[#" not in md2,
         "ni prefixe tronque ni empreinte (masquer des logs) dans le rapport partage")
verifier("| Libellé masqué A |" in md2 and "<td>Libellé masqué A</td>" in html2,
         "pseudonymes Libelle masque A, B... dans le tableau des depenses")
verifier("Version anonymisée" in md2 and "Version anonymisée" in html2,
         "le rapport anonymise le dit en tete")
verifier(ch2["html"].name == f"rapport_{mois[1]}_anonyme.html"
         and ch2["html"] != chemins["html"],
         "version anonymisee dans son propre fichier")
verifier(_html_mod.escape(grosses2[0]["libelle"]) in chemins["html"].read_text(encoding="utf-8"),
         "le rapport normal n'a pas ete ecrase par la version anonymisee")
alias2 = mod_rapport.pseudonymes(
    [{"libelle": "CB LIDL 4412 03/06 CARTE 1111"},
     {"libelle": "CB LIDL 4412 27/08 CARTE 9999"},
     {"libelle": "VIR SEPA JEAN DUPONT"}])
verifier(len(set(alias2.values())) == 2
         and alias2["CB LIDL 4412 03/06 CARTE 1111"] == alias2["CB LIDL 4412 27/08 CARTE 9999"],
         "meme commercant, meme pseudonyme ; commercants differents, lettres differentes")
verifier(not any(x in v for v in alias2.values() for x in ("JEA", "DUP", "LID")),
         "aucun debut de nom dans les pseudonymes (virement a un proche)")

print("\n=== 10. Classifieur optionnel ===")
etat = apprentissage.reentrainer(conn, cfg)
print(f"     {etat['statut']} : {etat['message']}")
verifier(etat["statut"] == "entraine", "classifieur entraine sur l'historique valide")
verifier(etat.get("justesse_apprentissage", 0) > 0.8,
         f"justesse apprentissage {etat.get('justesse_apprentissage')}")

print("\n=== 11. Interface web (client de test) ===")
from budgetbot import web
app = web.creer_app(cfg, db)
app.config["TESTING"] = True
c = app.test_client()
for route in ("/", "/valider", "/regles", "/style.css", "/script.js"):
    r = c.get(route)
    verifier(r.status_code == 200, f"GET {route} -> {r.status_code}")
# /rapport/<mois> rend la page d'application (chrome + iframe) ; le rapport
# lui-meme est servi par /rapport/<mois>/contenu.
r = c.get(f"/rapport/{mois[1]}")
verifier(r.status_code == 200 and b"iframe" in r.data,
         f"GET /rapport/{mois[1]} -> page bilan")
verifier(b"base64" in c.get(f"/rapport/{mois[1]}/contenu").data,
         f"GET /rapport/{mois[1]}/contenu -> rapport avec graphiques")
r = c.get("/rapport/pasunmois")
verifier(r.status_code == 404, "GET /rapport/pasunmois -> 404")

print()
print("=== 11b. Import depuis l'interface ===")
import io as _io
from budgetbot.configuration import DOSSIER_IMPORTS

# Le depot suit la base servie : une base jetable n'ecrit pas dans
# data/incoming, et deux personnes ne voient pas les fichiers de l'autre.
depot_test = configuration.dossier_imports(db)
nom_test = "recette_import_jetable.csv"
depose = depot_test / nom_test
try:
    # Apercu : analyse complete, mais AUCUNE ecriture en base
    avant_n = conn.execute("SELECT COUNT(*) n FROM transactions").fetchone()["n"]
    r = c.post("/importer/apercu",
               data={"fichier": (_io.BytesIO(csv1.read_bytes()), nom_test)},
               content_type="multipart/form-data")
    page_apercu = r.get_data(as_text=True)
    verifier(r.status_code == 200, f"POST /importer/apercu -> {r.status_code}")
    verifier("Format détecté" in page_apercu, "l'apercu affiche le format detecte")
    verifier("Catégorisation proposée" in page_apercu, "l'apercu affiche les propositions")
    apres_n = conn.execute("SELECT COUNT(*) n FROM transactions").fetchone()["n"]
    verifier(avant_n == apres_n, "l'apercu n'ecrit rien en base")

    # Confirmation : tout est deja en base (meme fichier), donc 0 nouvelle
    r = c.post("/importer/confirmer", data={"fichier": nom_test})
    verifier(r.status_code == 302 and "/valider" in r.headers["Location"],
             "la confirmation renvoie vers la validation")
    final_n = conn.execute("SELECT COUNT(*) n FROM transactions").fetchone()["n"]
    verifier(final_n == avant_n,
             f"import du meme releve : toujours {final_n} transactions")

    # Traversee de chemin : le formulaire ne doit pas pouvoir sortir de incoming
    for mechant in ["../../config/config.yaml", r"..\..\secret.csv"]:
        r = c.post("/importer/confirmer", data={"fichier": mechant})
        verifier(r.status_code in (302, 400),
                 f"chemin {mechant!r} refuse ({r.status_code})")

    # Fichier illisible : message utilisable, pas de trace Python
    r = c.post("/importer/apercu",
               data={"fichier": (_io.BytesIO(b"pas un csv du tout"), "invalide.csv")},
               content_type="multipart/form-data")
    corps = r.get_data(as_text=True)
    verifier("Import impossible" in corps, "fichier illisible -> page d'erreur claire")
    verifier("Traceback" not in corps, "aucune trace Python exposee a l'utilisateur")
    verifier(depose.exists() and not (DOSSIER_IMPORTS / nom_test).exists(),
             "le fichier televerse reste dans le depot de SA base")
finally:
    depose.unlink(missing_ok=True)
    (depot_test / "invalide.csv").unlink(missing_ok=True)

print()
print("=== 11c. Bilan et fraicheur du cache ===")
r = c.get("/rapport")
verifier(r.status_code == 302, "GET /rapport redirige vers le dernier mois")
m_bilan = r.headers["Location"].rsplit("/", 1)[-1]
verifier(c.get(f"/rapport/{m_bilan}").status_code == 200, "page bilan")
verifier(b"base64" in c.get(f"/rapport/{m_bilan}/contenu").data, "contenu du rapport")
r = c.get(f"/rapport/{m_bilan}/fichier")
verifier("attachment" in r.headers.get("Content-Disposition", ""),
         "telechargement du bilan")
verifier(c.get("/rapport/pasunmois").status_code == 404, "mois invalide -> 404")

# Un rapport en cache ne doit pas survivre a un changement de config ou de code :
# sinon un budget modifie n'apparaitrait jamais.
with app.test_request_context():
    fichier_rapport = configuration.dossier_rapports(db) / f"rapport_{m_bilan}.html"
verifier(fichier_rapport.exists(), "le rapport est bien mis en cache sur disque")

import os, time
avant_mtime = fichier_rapport.stat().st_mtime
# On "touche" la config : le cache doit etre considere perime
futur = time.time() + 10
os.utime(cfg.chemin_config, (futur, futur))
try:
    c.get(f"/rapport/{m_bilan}/contenu")
    verifier(fichier_rapport.stat().st_mtime > avant_mtime,
             "config modifiee -> rapport regenere (cache invalide)")
finally:
    maintenant = time.time()
    os.utime(cfg.chemin_config, (maintenant, maintenant))

print()
print("=== 12b. Virements internes ===")
from budgetbot import virements_internes

db_vir = tmp / f"virements_{tmp.name}.db"
conn_v = stockage.connexion(db_vir)
imp_v = stockage.enregistrer_import(conn_v, "vir.csv", "x", 0, None, None)


def _tx(uid, date_op, montant, compte, libelle="VIREMENT", categorie="a_classer",
        source="defaut", statut="a_valider"):
    return {"uid": uid, "date_op": date_op, "mois": date_op[:7], "libelle": libelle,
            "signature": libelle, "montant": montant, "compte": compte,
            "categorie": categorie, "source": source, "confiance": 0.0,
            "detail": None, "statut": statut}


stockage.inserer_transactions(conn_v, [
    # vraie paire : Boursobank -> Revolut, un jour d'ecart
    _tx("v_sortie", "2026-08-27", -1043.62, "00040123456", "VIR SEPA EMIS VERS REVOLUT"),
    _tx("v_entree", "2026-08-28", 1043.62, "compte_courant", "PAYMENT FROM MOI"),
    # meme compte : un remboursement, PAS un virement
    _tx("r_achat", "2026-08-10", -49.90, "compte_courant", "ACHAT"),
    _tx("r_rembourse", "2026-08-11", 49.90, "compte_courant", "REMBOURSEMENT"),
    # hors fenetre de jours
    _tx("f_sortie", "2026-07-01", -300.00, "00040123456", "VIR ANCIEN"),
    _tx("f_entree", "2026-07-20", 300.00, "compte_courant", "PAYMENT TARDIF"),
    # sous le montant minimum : coincidence trop probable
    _tx("p_sortie", "2026-08-05", -5.00, "00040123456", "PETIT"),
    _tx("p_entree", "2026-08-05", 5.00, "compte_courant", "PETIT"),
    # une regle a deja trouve la categorie : elle doit gagner
    _tx("l_loyer", "2026-08-15", -648.00, "00040123456", "LOYER",
        categorie="logement", source="regle"),
    _tx("l_face", "2026-08-15", 648.00, "compte_courant", "ENTREE 648"),
    # deja validee par l'utilisateur ailleurs : jamais ecrasee
    _tx("u_valide", "2026-08-20", -200.00, "00040123456", "VIR X",
        categorie="divers", source="manuel", statut="valide"),
    _tx("u_face", "2026-08-21", 200.00, "compte_courant", "ENTREE 200"),
], imp_v)

nb = virements_internes.apparier(conn_v, cfg)
cat = {r["uid"]: r["categorie"] for r in conn_v.execute("SELECT uid, categorie FROM transactions")}

verifier(cat["v_sortie"] == "virement_interne" and cat["v_entree"] == "virement_interne",
         "vraie paire entre deux comptes -> virement interne des deux cotes")
verifier(nb == 2, f"exactement 2 lignes marquees ({nb})")
verifier(cat["r_achat"] == "a_classer" and cat["r_rembourse"] == "a_classer",
         "meme compte : remboursement, pas apparie")
verifier(cat["f_sortie"] == "a_classer", "au-dela de la fenetre de jours : pas apparie")
verifier(cat["p_sortie"] == "a_classer", "sous le montant minimum : pas apparie")
verifier(cat["l_loyer"] == "logement", "une regle de config n'est jamais ecrasee")
verifier(cat["u_valide"] == "divers" and cat["u_face"] == "a_classer",
         "une decision deja validee n'est jamais ecrasee")

verifier(virements_internes.apparier(conn_v, cfg) == 0,
         "idempotent : relancer ne remarque rien")

# Exclusion des totaux : le virement ne doit gonfler ni depenses ni revenus.
syn_v = mod_budget.analyser_mois(conn_v, cfg, "2026-08")
verifier(syn_v.nb_virements_internes == 2,
         f"2 virements internes comptes a part ({syn_v.nb_virements_internes})")
verifier(all(l.categorie != "virement_interne" for l in syn_v.lignes),
         "aucune ligne de budget pour le virement interne")
verifier(syn_v.total_revenus < 1000 and syn_v.total_depenses < 1000,
         f"1 043,62 absent des totaux (revenus {syn_v.total_revenus}, "
         f"depenses {syn_v.total_depenses})")
grosses_v = mod_budget.plus_grosses_depenses(
    conn_v, "2026-08", 10, exclure=tuple(cfg.categories_hors_totaux()))
verifier(all(g["categorie"] != "virement_interne" for g in grosses_v),
         "virement interne absent des plus grosses depenses")
conn_v.close()

print("\n=== 12. Garde-fou reseau ===")
mauvais = configuration.Config(brut={**cfg.brut, "web": {"host": "0.0.0.0", "port": 8765}},
                               regles=cfg.regles, chemin_config=cfg.chemin_config,
                               chemin_regles=cfg.chemin_regles)
try:
    import yaml, copy
    brut = copy.deepcopy(cfg.brut); brut["web"]["host"] = "0.0.0.0"
    p = tmp / "mauvais.yaml"; p.write_text(yaml.safe_dump(brut, allow_unicode=True), encoding="utf-8")
    configuration.charger(p, cfg.chemin_regles)
    verifier(False, "config web.host=0.0.0.0 aurait du etre refusee")
except configuration.ErreurConfig as e:
    verifier("127.0.0.1" in str(e), f"web.host=0.0.0.0 refuse : {str(e)[:70]}...")

conn.close()
print()
print("=== 13. Reinitialisation ===")
from budgetbot import cli as _cli
conn_r = stockage.connexion(db)
avant = stockage.statistiques(conn_r)
conn_r.close()
verifier(avant["transactions"] > 0 and avant["regles_apprises"] > 0,
         f"base peuplee avant reset ({avant['transactions']} tx, "
         f"{avant['regles_apprises']} regles)")

code = _cli.main(["--db", str(db), "reinitialiser", "--oui"])
conn_r = stockage.connexion(db)
apres = stockage.statistiques(conn_r)
conn_r.close()
verifier(code == 0, "reinitialiser --oui -> code 0")
verifier(apres["transactions"] == 0, "transactions effacees")
verifier(apres["regles_apprises"] == avant["regles_apprises"],
         "regles apprises CONSERVEES par defaut (memoire de l'agent)")
sauvegarde = db.with_name(db.name + ".avant-reinitialisation")
verifier(sauvegarde.exists(), "copie de secours creee avant effacement")

code = _cli.main(["--db", str(db), "reinitialiser", "--oui", "--tout"])
conn_r = stockage.connexion(db)
final = stockage.statistiques(conn_r)
conn_r.close()
verifier(final["regles_apprises"] == 0 and final["corrections"] == 0,
         "--tout efface aussi regles et corrections")

print()
print("=== 14. Periodes : annee et depuis le debut ===")
db_p = tmp / f"periodes_{tmp.name}.db"
conn_p = stockage.connexion(db_p)
imp_p = stockage.enregistrer_import(conn_p, "p.csv", "p", 0, None, None)


def _txp(uid, date_op, montant, categorie):
    return {"uid": uid, "date_op": date_op, "mois": date_op[:7], "libelle": uid,
            "signature": uid, "montant": montant, "compte": "c",
            "categorie": categorie, "source": "regle", "confiance": 0.9,
            "detail": None, "statut": "valide"}


stockage.inserer_transactions(conn_p, [
    # 2025 : mars et avril seulement
    _txp("a1", "2025-03-10", -100.0, "alimentation"),
    _txp("a2", "2025-04-10", -200.0, "alimentation"),
    # 2026 : mars, avril, mai
    _txp("b1", "2026-03-10", -150.0, "alimentation"),
    _txp("b2", "2026-04-10", -150.0, "alimentation"),
    _txp("b3", "2026-05-10", -150.0, "alimentation"),
    _txp("s1", "2026-03-02", 2000.0, "revenus"),
], imp_p)

p26 = mod_budget.construire_periode(conn_p, "2026")
verifier(p26.mois == ("2026-03", "2026-04", "2026-05"),
         f"annee 2026 : seuls les mois avec donnees ({p26.mois})")
verifier(p26.mois_comparaison == ("2025-03", "2025-04"),
         f"comparaison a perimetre egal : memes mois de 2025 ({p26.mois_comparaison})")
s26 = mod_budget.analyser_periode(conn_p, cfg, p26)
ali = [l for l in s26.lignes if l.categorie == "alimentation"][0]
verifier(ali.realise == 450.0, f"cumul annuel alimentation = 450 ({ali.realise})")
verifier(ali.budget == cfg.budgets["alimentation"] * 3,
         f"budget = mensuel x 3 mois couverts ({ali.budget})")
verifier(ali.mois_precedent == 300.0,
         f"comparaison N-1 sur mars-avril uniquement = 300 ({ali.mois_precedent})")
verifier(ali.moyenne_3_mois == 150.0, f"moyenne mensuelle = 150 ({ali.moyenne_3_mois})")
verifier(ali.projection is None, "pas de projection hors vue mois")
verifier(s26.total_revenus == 2000.0, "revenus cumules sur l'annee")

ptout = mod_budget.construire_periode(conn_p, "tout")
verifier(ptout.nb_mois == 5, f"depuis le debut : 5 mois couverts ({ptout.nb_mois})")
verifier(ptout.libelle_comparaison == "", "depuis le debut : pas de comparaison")
stout = mod_budget.analyser_periode(conn_p, cfg, ptout)
verifier([l for l in stout.lignes if l.categorie == "alimentation"][0].realise == 750.0,
         "depuis le debut : cumul total = 750")
verifier(len(mod_budget.serie_periode(conn_p, cfg, ptout)) == 5,
         "serie mensuelle sur 5 points (historique < 24 mois)")
verifier(not mod_budget.code_periode_valide("2026-13")
         and not mod_budget.code_periode_valide("20xx")
         and mod_budget.code_periode_valide("tout"), "codes de periode valides / invalides")

ch_p = mod_rapport.generer(conn_p, cfg, "2026", ("html",))
html_p = ch_p["html"].read_text(encoding="utf-8")
verifier("année 2026" in html_p and "mêmes mois" in html_p,
         "rapport annuel : titre et colonne de comparaison")
ch_t = mod_rapport.generer(conn_p, cfg, "tout", ("html",))
verifier("depuis le début" in ch_t["html"].read_text(encoding="utf-8"),
         "rapport depuis le debut genere")
conn_p.close()

print()
print("=== 15. Reglages depuis l'interface ===")
from budgetbot import reglages as mod_reglages

# Copie de config dediee : chaque ecriture va dans SA personnalisation.yaml.
dossier_r = tmp / "config_reglages"
dossier_r.mkdir()
_shutil.copy(_dossier_cfg / "config.yaml", dossier_r / "config.yaml")
_shutil.copy(_dossier_cfg / "rules.yaml", dossier_r / "rules.yaml")
cfg_r = configuration.charger(dossier_r / "config.yaml", dossier_r / "rules.yaml")
texte_config_origine = (dossier_r / "config.yaml").read_text(encoding="utf-8")

db_r = tmp / f"reglages_{tmp.name}.db"
app_r = web.creer_app(cfg_r, db_r)
app_r.config["TESTING"] = True
cr = app_r.test_client()

verifier(cr.get("/reglages").status_code == 200, "GET /reglages -> 200")

# Budget modifie : visible immediatement, sans redemarrage
r = cr.post("/reglages", data={"action": "categories", "budget__alimentation": "380"})
verifier(r.status_code == 302, "enregistrement d'un budget -> redirection")
verifier(cfg_r.budgets.get("alimentation") == 380.0,
         f"budget pris en compte a chaud ({cfg_r.budgets.get('alimentation')})")
verifier((dossier_r / "config.yaml").read_text(encoding="utf-8") == texte_config_origine,
         "config.yaml jamais reecrit (commentaires intacts)")
verifier((dossier_r / "personnalisation.yaml").exists(),
         "modification ecrite dans personnalisation.yaml")

# Seuils
r = cr.post("/reglages", data={"action": "alertes", "seuil_warning": "70",
                                "seuil_alerte": "95", "projection_activee": "on",
                                "seuil_projection": "100"})
verifier(abs(cfg_r.seuil_warning - 0.70) < 1e-9 and abs(cfg_r.seuil_alerte - 0.95) < 1e-9,
         f"seuils modifies ({cfg_r.seuil_warning}, {cfg_r.seuil_alerte})")
r = cr.post("/reglages", data={"action": "alertes", "seuil_warning": "90",
                                "seuil_alerte": "80", "seuil_projection": "100"})
verifier(r.status_code == 200 and "inférieur ou égal" in r.get_data(as_text=True),
         "avertissement > alerte refuse avec un message")
verifier(abs(cfg_r.seuil_warning - 0.70) < 1e-9, "saisie refusee : ancien seuil conserve")

# Nouvelle categorie
r = cr.post("/reglages", data={"action": "ajouter", "libelle": "Resto d'Alex",
                                "type": "depense", "budget": "150",
                                "couleur": "#5b8fa8"})
verifier("resto_d_alex" in cfg_r.categories, "categorie ajoutee (cle derivee du nom)")
verifier(cfg_r.budgets.get("resto_d_alex") == 150.0, "budget de la nouvelle categorie")
page_r = cr.get("/reglages").get_data(as_text=True)
verifier("data-confirm=" in page_r and "confirm(this.dataset.confirm)" in page_r,
         "suppression confirmee via data-attribut (apostrophe sans risque)")
i_enreg = page_r.find("value='categories'")
i_suppr = page_r.find("value='supprimer:")
verifier(0 <= i_enreg < i_suppr,
         "bouton par defaut du formulaire (touche Entree) = enregistrer, pas supprimer")
verifier(cr.post("/reglages", data={"action": "ajouter", "libelle": "resto d'alex",
                                    "type": "depense"}).status_code == 200,
         "doublon de nom refuse")

# Revenu : budget ignore
cr.post("/reglages", data={"action": "ajouter", "libelle": "Primes", "type": "revenu",
                           "budget": "999"})
verifier("primes" in cfg_r.categories and cfg_r.budgets.get("primes") is None,
         "une categorie de revenu n'a jamais de budget")

# Categorie de base : non supprimable ; technique : type verrouille
verifier(cr.post("/reglages", data={"action": "supprimer:alimentation"}).status_code == 200
         and "alimentation" in cfg_r.categories,
         "categorie de base non supprimable")
cr.post("/reglages", data={"action": "categories", "type__a_classer": "depense",
                           "type__virement_interne": "depense"})
verifier(cfg_r.type_categorie("a_classer") == "technique"
         and cfg_r.type_categorie("virement_interne") == "transfert",
         "types techniques verrouilles (a classer, virement interne)")

# Suppression : transactions reclassees, pas perdues
conn_r = stockage.connexion(db_r)
imp_r = stockage.enregistrer_import(conn_r, "r.csv", "r", 0, None, None)
stockage.inserer_transactions(conn_r, [
    {"uid": "resto1", "date_op": "2026-09-01", "mois": "2026-09", "libelle": "RESTO",
     "signature": "RESTO", "montant": -30.0, "compte": "c", "categorie": "resto_d_alex",
     "source": "manuel", "confiance": 1.0, "detail": None, "statut": "valide"}], imp_r)
stockage.upsert_regle_apprise(conn_r, "RESTO", "resto_d_alex")
conn_r.close()

r = cr.post("/reglages", data={"action": "supprimer:resto_d_alex"})
verifier("resto_d_alex" not in cfg_r.categories, "categorie creee supprimee")
conn_r = stockage.connexion(db_r)
tx = stockage.transaction(conn_r, "resto1")
verifier(tx["categorie"] == "a_classer" and tx["statut"] == "a_valider",
         "ses transactions repassent en validation (rien de perdu)")
verifier(not any(rg["categorie"] == "resto_d_alex" for rg in stockage.regles_apprises(conn_r)),
         "regles apprises orphelines supprimees")
conn_r.close()

# Edition a la main d'un fichier : rechargement a chaud, et fichier casse tolere
(dossier_r / "personnalisation.yaml").write_text(
    "budgets:\n  transport: 222\n", encoding="utf-8")
cr.get("/")
verifier(cfg_r.budgets.get("transport") == 222.0,
         "edition manuelle de personnalisation.yaml prise en compte a chaud")
(dossier_r / "personnalisation.yaml").write_text(
    "budgets:\n  categorie_fantome: 10\n", encoding="utf-8")
page_casse = cr.get("/").get_data(as_text=True)
verifier("Configuration invalide" in page_casse, "config invalide signalee dans l'interface")
verifier(cfg_r.budgets.get("transport") == 222.0,
         "config invalide : la derniere configuration valide reste active")

print()
print("=== 16. PWA, acces Tailscale, echappement ===")
dossier_d = tmp / "config_distant"
dossier_d.mkdir()
_shutil.copy(_dossier_cfg / "config.yaml", dossier_d / "config.yaml")
_shutil.copy(_dossier_cfg / "rules.yaml", dossier_d / "rules.yaml")
cfg_d = configuration.charger(dossier_d / "config.yaml", dossier_d / "rules.yaml")
db_d = tmp / f"distant_{tmp.name}.db"

# Libelle piege : balises et apostrophe, comme un CSV malveillant ou "L'OCCITANE"
conn_d = stockage.connexion(db_d)
imp_d = stockage.enregistrer_import(conn_d, "d.csv", "d", 0, None, None)
stockage.inserer_transactions(conn_d, [
    {"uid": "xss1", "date_op": "2026-09-01", "mois": "2026-09",
     "libelle": "L'OCCITANE <script>alert(1)</script>",
     "signature": "L'OCCITANE <SCRIPT>", "montant": -12.0, "compte": "c",
     "categorie": "a_classer", "source": "defaut", "confiance": 0.0,
     "detail": "<b>detail</b>", "statut": "a_valider"}], imp_d)
conn_d.close()

app_d = web.creer_app(cfg_d, db_d)
app_d.config["TESTING"] = True
app_d.config["PORT_DISTANT"] = 8766
cd = app_d.test_client()
LOCAL = {"SERVER_PORT": "8765"}
DISTANT = {"SERVER_PORT": "8766"}

# --- echappement ------------------------------------------------------------
page_v = cd.get("/valider", environ_overrides=LOCAL).get_data(as_text=True)
verifier("<script>alert(1)</script>" not in page_v,
         "libelle bancaire echappe (pas d'injection de script)")
verifier("L&#x27;OCCITANE" in page_v, "apostrophe d'un libelle preservee a l'affichage")
verifier("<table><table" not in page_v.replace("\n", "") and "cartes-mobile" in page_v,
         "tableau de validation unique, mise en page mobile active")
reflechi = cd.get("/valider?message=<img src=x onerror=alert(1)>",
                  environ_overrides=LOCAL).get_data(as_text=True)
verifier("<img src=x" not in reflechi, "message passe dans l'URL echappe (XSS reflechie)")

# --- en-tetes ---------------------------------------------------------------
r = cd.get("/", environ_overrides=LOCAL)
verifier(r.headers.get("Cache-Control") == "no-store",
         "pages de donnees : Cache-Control no-store")
verifier(r.headers.get("X-Content-Type-Options") == "nosniff", "en-tete nosniff")

# --- PWA ----------------------------------------------------------------------
r = cd.get("/manifest.webmanifest", environ_overrides=LOCAL)
import json as _json
man = _json.loads(r.get_data(as_text=True))
verifier(r.status_code == 200 and man["display"] == "standalone"
         and any(i.get("purpose") == "maskable" for i in man["icons"]),
         "manifeste installable (standalone, icone maskable)")
for chemin_i in ("/icone-180.png", "/icone-192.png", "/icone-512.png",
                 "/icone-maskable-512.png"):
    ri = cd.get(chemin_i, environ_overrides=LOCAL)
    verifier(ri.status_code == 200 and ri.data[:8] == b"\x89PNG\r\n\x1a\n",
             f"{chemin_i} : PNG valide")
verifier(cd.get("/icone-999.png", environ_overrides=LOCAL).status_code == 404,
         "taille d'icone non prevue -> 404")
sw = cd.get("/sw.js", environ_overrides=LOCAL)
code_sw = sw.get_data(as_text=True)
verifier(sw.status_code == 200 and "__VERSION__" not in code_sw
         and sw.headers.get("Cache-Control") == "no-cache",
         "service worker servi, version calculee, jamais fige en cache")
verifier("navigate" in code_sw and "/valider" not in code_sw and "/rapport" not in code_sw,
         "service worker : aucune page de donnees dans le cache")
page_accueil = cd.get("/", environ_overrides=LOCAL).get_data(as_text=True)
verifier("apple-touch-icon" in page_accueil and "manifest.webmanifest" in page_accueil,
         "balises iOS et manifeste presentes")
hl = cd.get("/hors-ligne", environ_overrides=LOCAL).get_data(as_text=True)
verifier("injoignable" in hl and "EUR" not in hl, "page hors ligne sans aucune donnee")

# --- acces distant ---------------------------------------------------------------
verifier(cd.get("/", environ_overrides=LOCAL).status_code == 200,
         "port local : pas de controle (navigateur du PC)")

cfg_d.brut["acces_distant"] = {"actif": False, "port": 8766, "utilisateurs_autorises": []}
verifier(cd.get("/", environ_overrides=DISTANT,
                headers={"Tailscale-User-Login": "moi@exemple.com"}).status_code == 403,
         "port distant avec acces desactive -> 403")

cfg_d.brut["acces_distant"] = {"actif": True, "port": 8766, "utilisateurs_autorises": []}
verifier(cd.get("/", environ_overrides=DISTANT).status_code == 403,
         "port distant sans identite Tailscale (appareil tagge) -> 403")
verifier(cd.get("/manifest.webmanifest", environ_overrides=DISTANT).status_code == 403,
         "port distant : meme le manifeste exige une identite")
verifier(cd.get("/", environ_overrides=DISTANT,
                headers={"Tailscale-User-Login": "moi@exemple.com"}).status_code == 200,
         "port distant avec identite d'un utilisateur du tailnet -> 200")

cfg_d.brut["acces_distant"] = {"actif": True, "port": 8766,
                               "utilisateurs_autorises": ["moi@exemple.com"]}
verifier(cd.get("/", environ_overrides=DISTANT,
                headers={"Tailscale-User-Login": "intrus@exemple.com"}).status_code == 403,
         "liste d'autorises : autre utilisateur -> 403")
verifier(cd.get("/", environ_overrides=DISTANT,
                headers={"Tailscale-User-Login": "MOI@exemple.com"}).status_code == 200,
         "liste d'autorises : utilisateur autorise (casse ignoree) -> 200")

try:
    brut_d = dict(cfg_d.brut)
    import yaml as _yaml
    brut_d["acces_distant"] = {"actif": True,
                               "port": int((brut_d.get("web") or {}).get("port", 8765))}
    (tmp / "port_identique.yaml").write_text(_yaml.safe_dump(brut_d, allow_unicode=True),
                                             encoding="utf-8")
    configuration.charger(tmp / "port_identique.yaml", dossier_d / "rules.yaml")
    verifier(False, "port distant = port web aurait du etre refuse")
except configuration.ErreurConfig:
    verifier(True, "port distant identique au port web refuse")

print()
print("=== 17. Arriere-plan : service, ouvrir, arreter ===")
import logging as _logging
from budgetbot import arriere_plan, cli as _cli_ap

# --- garde-fou d'arret : on ne tue que BudgetBot ---------------------------
_lignes = {}
_orig_ligne, _orig_pid, _orig_run = (arriere_plan.ligne_de_commande,
                                     arriere_plan.pid_ecoutant,
                                     arriere_plan.subprocess.run)
arriere_plan.ligne_de_commande = lambda pid: _lignes.get(pid, "")
try:
    _lignes.update({
        1: r'"C:\Dev\BudgetBot\.venv\Scripts\pythonw.exe" -m budgetbot service',
        2: r'"C:\Python311\pythonw.exe"   -m   BudgetBot   web',
        3: r'"C:\Dev\BudgetBot\autre_outil.exe" --serve 8765',
        4: r'"C:\Python311\python.exe" -m http.server 8765',
    })
    verifier(arriere_plan.est_budgetbot(1), "service BudgetBot reconnu")
    verifier(arriere_plan.est_budgetbot(2), "reconnu malgre casse et espaces multiples")
    verifier(not arriere_plan.est_budgetbot(3),
             "programme lance depuis le dossier BudgetBot NON reconnu comme BudgetBot")
    verifier(not arriere_plan.est_budgetbot(4), "autre serveur Python NON reconnu")

    _tues = []
    arriere_plan.subprocess.run = lambda cmd, **kw: _tues.append(cmd)
    arriere_plan.pid_ecoutant = lambda port: 4
    ok_arret, msg_arret = arriere_plan.arreter(8765)
    verifier(not ok_arret and not _tues and "autre programme" in msg_arret,
             "arreter refuse de tuer un processus etranger")
    arriere_plan.pid_ecoutant = lambda port: None
    import socket as _socket_a
    _prise_a = _socket_a.socket()
    _prise_a.bind(("127.0.0.1", 0))
    _prise_a.listen(1)
    _port_a = _prise_a.getsockname()[1]
    ok_arret, msg_arret = arriere_plan.arreter(_port_a)
    verifier(not ok_arret and not _tues and "impossible de savoir" in msg_arret,
             "port qui repond, programme introuvable : le dit, ne pretend pas « pas lance »")
    _prise_a.close()
    ok_arret, msg_arret = arriere_plan.arreter(_port_a)
    verifier(ok_arret and not _tues, "arreter sans serveur lance : rien a faire")
finally:
    arriere_plan.ligne_de_commande = _orig_ligne
    arriere_plan.pid_ecoutant = _orig_pid
    arriere_plan.subprocess.run = _orig_run

# --- journal : pythonw n'a ni stdout ni stderr ------------------------------
import sys as _sys
_sauve_out, _sauve_err = _sys.stdout, _sys.stderr
_sauve_handlers, _sauve_niveau = _logging.getLogger().handlers[:], _logging.getLogger().level
journal_test = tmp / "logs" / "budgetbot.log"
try:
    arriere_plan.configurer_journal(journal_test)
    print("ligne ecrite par print")
    print("erreur ecrite sur stderr", file=_sys.stderr)
    _sys.stdout.flush()
    _sys.stderr.flush()
    for _h in _logging.getLogger().handlers:
        _h.flush()
finally:
    for _h in _logging.getLogger().handlers:
        _h.close()
    _logging.getLogger().handlers[:] = _sauve_handlers
    _logging.getLogger().setLevel(_sauve_niveau)
    _sys.stdout, _sys.stderr = _sauve_out, _sauve_err
contenu_journal = journal_test.read_text(encoding="utf-8")
verifier("ligne ecrite par print" in contenu_journal, "print redirige dans le journal")
verifier("budgetbot.erreurs erreur ecrite sur stderr" in contenu_journal,
         "stderr redirige et marque comme erreur")

# --- options transmises au service detache ------------------------------------
_args = _cli_ap.construire_parseur().parse_args(
    ["--config", "x/config.yaml", "--db", "y/base.db", "ouvrir"])
_opts = _cli_ap._options_globales(_args)
verifier(_opts[0] == "--config" and _opts[2] == "--db" and "--regles" not in _opts
         and pathlib.Path(_opts[1]).is_absolute(),
         "ouvrir transmet --config/--db en chemins absolus au service")
for _cmd in ("service", "ouvrir", "arreter"):
    verifier(_cli_ap.construire_parseur().parse_args([_cmd]).fonction.__name__
             == f"cmd_{_cmd}", f"commande '{_cmd}' disponible")

# --- raccourcis : chemins avec apostrophe correctement echappes ----------------
import importlib.util as _ilu
_spec = _ilu.spec_from_file_location(
    "creer_raccourcis", configuration.RACINE / "outils" / "creer_raccourcis.py")
_outil = _ilu.module_from_spec(_spec)
_spec.loader.exec_module(_outil)
verifier(_outil._ps("C:\\Users\\l'ami\\Démarrage") == "'C:\\Users\\l''ami\\Démarrage'",
         "chemin avec apostrophe echappe pour PowerShell")

print()
print("=== 18. Totaux justes et detail par categorie ===")
dossier_t = tmp / "config_totaux"
dossier_t.mkdir()
_shutil.copy(_dossier_cfg / "config.yaml", dossier_t / "config.yaml")
_shutil.copy(_dossier_cfg / "rules.yaml", dossier_t / "rules.yaml")
cfg_t = configuration.charger(dossier_t / "config.yaml", dossier_t / "rules.yaml")
db_t = tmp / f"totaux_{tmp.name}.db"
conn_t = stockage.connexion(db_t)
imp_t = stockage.enregistrer_import(conn_t, "t.csv", "t", 0, None, None)


def _tt(uid, montant, categorie, libelle=None, compte="A", statut="valide", date_op="2026-03-10"):
    lib = libelle or uid.upper()
    return {"uid": uid, "date_op": date_op, "mois": date_op[:7], "libelle": lib,
            "signature": lib, "montant": montant, "compte": compte,
            "categorie": categorie, "source": "manuel", "confiance": 1.0,
            "detail": None, "statut": statut}


stockage.inserer_transactions(conn_t, [
    _tt("salaire", 2000.0, "revenus"),
    _tt("courses", -100.0, "alimentation"),
    _tt("livret", -300.0, "epargne", "VERSEMENT LIVRET"),
    _tt("rachat_av", 1000.0, "epargne", "RACHAT ASSURANCE VIE"),
    _tt("vers_revolut", -500.0, "virement_interne", "VIR VERS REVOLUT"),
    _tt("inconnu", -40.0, "a_classer", "OPERATION <script>alert(1)</script>",
        statut="a_valider"),
    _tt("papa1", -5000.0, "divers", "VIR PAPA", date_op="2026-03-11"),
    _tt("papa2", -5000.0, "divers", "VIR PAPA", date_op="2026-03-12"),
    _tt("tata1", -200.0, "divers", "VIR TATA", date_op="2026-03-13"),
    _tt("tata2", -200.0, "divers", "VIR TATA", date_op="2026-03-14"),
], imp_t)

s_t = mod_budget.analyser_periode(conn_t, cfg_t, mod_budget.construire_periode(conn_t, "tout"))
verifier(s_t.total_epargne == -700.0,
         f"epargne nette signee : 300 verses - 1000 retires = -700 ({s_t.total_epargne})")
verifier(s_t.total_depenses == 10540.0,
         f"depenses = 10 500 + 40 non classes, comptes en attendant ({s_t.total_depenses})")
verifier(round(s_t.solde, 2) == -7840.0,
         f"excedent = 2000 - 10540 + 700 = -7840 ({round(s_t.solde, 2)})")
verifier(s_t.net_a_classer == -40.0 and s_t.net_virements_internes == -500.0,
         "montants non classes et virements internes suivis a part")
verifier(s_t.flux_reel == -8340.0, f"flux reel = somme brute = -8340 ({s_t.flux_reel})")
verifier(abs(s_t.flux_reel - (s_t.solde + s_t.apport_epargne + s_t.net_virements_internes))
         < 0.01, "rapprochement exact au centime (epargne et virements internes en ecart)")
ep_t = [l for l in s_t.lignes if l.categorie == "epargne"][0]
verifier(mod_budget.mention(ep_t) == "APPORT NET DE L'ÉPARGNE",
         "epargne venue du livret annoncee comme apport, pas en pourcentage")
verifier(s_t.gains_epargne == 700.0 and s_t.apport_epargne == 0.0,
         f"sans capital declare : 1000 retires sur 300 places = 300 de capital repris, "
         f"700 de gain en revenus ({s_t.gains_epargne}, {s_t.apport_epargne})")
verifier(mod_budget.texte_realise(ep_t, "EUR") == "+700,00 EUR",
         f"colonne realise de l'epargne : {mod_budget.texte_realise(ep_t, 'EUR')!r}")
verifier(round(s_t.total_revenus - s_t.total_depenses, 2) == round(s_t.solde, 2)
         and s_t.total_revenus == 2700.0,
         "excedent = revenus (gain d'epargne compris) - depenses")
conn_t.close()

app_t = web.creer_app(cfg_t, db_t)
app_t.config["TESTING"] = True
ct = app_t.test_client()

accueil_t = ct.get("/?periode=tout").get_data(as_text=True)
verifier("/categorie/divers?periode=tout" in accueil_t, "tableau de bord : categories cliquables")
verifier("/categorie/revenus?periode=tout" in accueil_t and "Excédent" not in accueil_t
         and "Déficit" in accueil_t, "tuiles : revenus cliquable, deficit nomme comme tel")
verifier("Solde</div>" not in accueil_t, "plus de tuile « Solde » ambigue")
verifier("réellement entré" in accueil_t and "/categorie/a_classer?periode=tout" in accueil_t,
         "rapprochement affiche, avec lien vers le non classe")

r = ct.get("/categorie/divers?periode=tout")
page_d = r.get_data(as_text=True)
verifier(r.status_code == 200 and page_d.count("VIR PAPA") >= 2 and "COURSES" not in page_d,
         "detail : uniquement les operations de la categorie")
verifier(ct.get("/categorie/inexistante").status_code == 404, "categorie inconnue -> 404")
page_ac = ct.get("/categorie/a_classer?periode=tout").get_data(as_text=True)
verifier("<script>alert(1)</script>" not in page_ac, "detail : libelles echappes")
verifier("2026-03" in ct.get("/categorie/divers?periode=2026-02").get_data(as_text=True)
         or "Aucune opération" in ct.get("/categorie/divers?periode=2026-02").get_data(as_text=True),
         "detail : periode sans operation geree")

# Reclasser une ligne SANS la case : l'autre ligne du meme libelle ne bouge pas
r = ct.post("/categorie/divers?periode=tout",
            data={"uid": ["tata1", "tata2"], "cat__tata1": "virement_interne",
                  "cat__tata2": "divers"})
verifier(r.status_code == 302, "enregistrement -> redirection")
conn_t = stockage.connexion(db_t)
verifier(stockage.transaction(conn_t, "tata1")["categorie"] == "virement_interne"
         and stockage.transaction(conn_t, "tata2")["categorie"] == "divers",
         "sans la case : seule la ligne modifiee change")
verifier(any(rg["motif"] == "VIR TATA" and rg["categorie"] == "virement_interne"
             for rg in stockage.regles_apprises(conn_t)),
         "la correction devient une regle apprise")
conn_t.close()

# AVEC la case : toutes les operations du libelle, deja validees comprises
ct.post("/categorie/divers?periode=tout",
        data={"uid": ["papa1", "papa2"], "cat__papa1": "virement_interne",
              "cat__papa2": "divers", "appliquer_tous": "on"})
conn_t = stockage.connexion(db_t)
verifier(stockage.transaction(conn_t, "papa1")["categorie"] == "virement_interne"
         and stockage.transaction(conn_t, "papa2")["categorie"] == "virement_interne",
         "avec la case : toutes les operations du meme libelle reclassees")
verifier(stockage.transaction(conn_t, "papa2")["statut"] == "valide",
         "statut des lignes deja validees conserve")
s_t2 = mod_budget.analyser_periode(conn_t, cfg_t, mod_budget.construire_periode(conn_t, "tout"))
verifier(s_t2.total_depenses == 340.0,
         f"apres reclassement, les virements ne comptent plus en depenses ({s_t2.total_depenses})")
verifier(abs(s_t2.flux_reel - (s_t2.solde + s_t2.apport_epargne
                                + s_t2.net_virements_internes)) < 0.01,
         "rapprochement toujours exact apres reclassement")
conn_t.close()

verifier("/categorie/divers?periode=tout" in ct.get("/reglages").get_data(as_text=True),
         "reglages : le nombre d'operations mene au detail")

accueil_ep = ct.get("/?periode=tout").get_data(as_text=True)
verifier("dont +700,00 EUR gagnés sur ton épargne" in accueil_ep,
         "tuile Revenus : le gain d'epargne y est, et dit")
verifier("revenus + dépenses</div>" in accueil_ep and "revenus + dépenses + épargne"
         not in accueil_ep, "formule de l'excedent affichee, sans l'epargne")
page_ep = ct.get("/categorie/epargne?periode=tout").get_data(as_text=True)
verifier("Net négatif = argent placé" in page_ep and "+700,00 EUR" in page_ep
         and "Gains (en revenus)" in page_ep,
         "detail epargne : net, gain et explication dans le meme sens")
verifier("versé sur ton épargne ; négatif = retiré" not in page_ep,
         "ancienne explication inversee supprimee")

print()
print("=== 19. Categorie de revenu remplie de sorties ===")
dossier_n = tmp / "config_revneg"
dossier_n.mkdir()
_shutil.copy(_dossier_cfg / "config.yaml", dossier_n / "config.yaml")
_shutil.copy(_dossier_cfg / "rules.yaml", dossier_n / "rules.yaml")
(dossier_n / "personnalisation.yaml").write_text(
    "categories:\n  virement:\n    libelle: Virement\n    couleur: '#5b8fa8'\n"
    "    type: revenu\n", encoding="utf-8")
cfg_n = configuration.charger(dossier_n / "config.yaml", dossier_n / "rules.yaml")
db_n = tmp / f"revneg_{tmp.name}.db"
conn_n = stockage.connexion(db_n)
imp_n = stockage.enregistrer_import(conn_n, "n.csv", "n", 0, None, None)
stockage.inserer_transactions(conn_n, [
    _tt("sal", 2000.0, "revenus"),
    _tt("vir_out", -5000.0, "virement", "VIR VERS X"),
    _tt("vir_in", 150.0, "virement", "VIR DE X"),
], imp_n)
s_n = mod_budget.analyser_periode(conn_n, cfg_n, mod_budget.construire_periode(conn_n, "tout"))
verifier(s_n.revenus_negatifs == [("virement", 4850.0)],
         f"categorie revenu a sorties nettes detectee ({s_n.revenus_negatifs})")
conn_n.close()
app_n = web.creer_app(cfg_n, db_n)
app_n.config["TESTING"] = True
page_n = app_n.test_client().get("/?periode=tout").get_data(as_text=True)
verifier("fait baisser tes revenus" in page_n and "/categorie/virement?periode=tout" in page_n,
         "avertissement affiche avec lien vers les operations")
verifier("fait baisser tes revenus" not in ct.get("/?periode=tout").get_data(as_text=True),
         "pas d'avertissement quand les revenus sont sains")

print()
print("=== 20. Revenus et virements accessibles depuis le tableau de bord ===")
accueil_hb = ct.get("/?periode=tout").get_data(as_text=True)
verifier("Revenus et virements" in accueil_hb, "section Revenus et virements affichee")
verifier("/categorie/virement_interne?periode=tout" in accueil_hb.split("Revenus et virements")[1]
         and "/categorie/revenus?periode=tout" in accueil_hb.split("Revenus et virements")[1],
         "virements internes et revenus cliquables dans cette section")
verifier("exclu des totaux" in accueil_hb, "role hors totaux explique")
page_vi = ct.get("/categorie/virement_interne?periode=tout").get_data(as_text=True)
verifier("VIR VERS REVOLUT" in page_vi and "name='cat__vers_revolut'" in page_vi,
         "ligne de virement interne modifiable depuis son detail")
r_vi = ct.post("/categorie/virement_interne?periode=tout",
               data={"uid": ["vers_revolut"], "cat__vers_revolut": "divers"})
conn_vi = stockage.connexion(db_t)
verifier(r_vi.status_code == 302
         and stockage.transaction(conn_vi, "vers_revolut")["categorie"] == "divers",
         "virement interne reclasse en depense")
conn_vi.close()

verifier(mod_budget.formater_montant(-0.0, "EUR") == "0,00 EUR"
         and mod_budget.formater_montant(-0.001, "EUR") == "0,00 EUR"
         and mod_budget.formater_montant(-1234.5, "EUR") == "-1 234,50 EUR",
         "zero negatif jamais affiche comme -0,00")

print()
print("=== 21. Signe bancaire sur tous les montants realises ===")
conn_sb = stockage.connexion(db_t)
s_sb = mod_budget.analyser_periode(conn_sb, cfg_t, mod_budget.construire_periode(conn_sb, "tout"))
conn_sb.close()
accueil_sb = ct.get("/?periode=tout").get_data(as_text=True)
attendu_dep = mod_budget.texte_signe(-s_sb.total_depenses, "EUR")
verifier(attendu_dep.startswith("-") and attendu_dep in accueil_sb,
         f"tuile Depenses negative ({attendu_dep})")
verifier("+2 000,00 EUR" in accueil_sb, "tuile Revenus positive (+2 000,00)")
ali_sb = accueil_sb.split("Alimentation</a></td>")[1][:200]
verifier("-100,00 EUR" in ali_sb, "colonne Realise : depense en negatif (-100,00)")
ligne_sb = [l for l in s_sb.lignes if l.categorie == "alimentation"][0]
verifier(mod_budget.texte_realise(ligne_sb, "EUR") == "-100,00 EUR"
         and mod_budget.texte_realise(ep_t, "EUR") == "+700,00 EUR",
         "meme convention pour une depense et pour l'epargne")
verifier(mod_budget.texte_signe(None) == "—" and mod_budget.texte_signe(0.0, "EUR") == "0,00 EUR",
         "valeurs absentes et nulles sans signe")
verifier(round(s_sb.total_revenus - s_sb.total_depenses + s_sb.apport_epargne, 2)
         == round(s_sb.solde, 2), "excedent = somme des trois montants signes")

print()
print("=== 22. Profils : une instance par personne ===")
from budgetbot import profils as mod_profils

# Bac a sable : on ne touche jamais le vrai dossier profils/.
_vrais_profils = mod_profils.DOSSIER_PROFILS
mod_profils.DOSSIER_PROFILS = tmp / "profils"
try:
    verifier(mod_profils.cle_depuis_nom("Zoé Dupont-Martin") == "zoe_dupont_martin",
             "cle_depuis_nom : accents, espaces et tirets normalises")
    for mauvais in ("", "   ", "???", "config", "principal"):
        try:
            mod_profils.cle_depuis_nom(mauvais)
            verifier(False, f"nom {mauvais!r} aurait du etre refuse")
        except mod_profils.ErreurProfil:
            verifier(True, f"nom {mauvais!r} refuse")

    # adapter_config : 4 reglages reecrits, tous les commentaires conserves
    source = (configuration.DOSSIER_CONFIG / "config.yaml").read_text(encoding="utf-8")
    adapte = mod_profils.adapter_config(source, 8775, 8776, ["marie@github"])
    verifier("\n  port: 8775\n" in adapte and "port: 8776" in adapte,
             "adapter_config : les deux ports sont reecrits")
    verifier('utilisateurs_autorises: ["marie@github"]' in adapte,
             "adapter_config : identite Tailscale du profil")
    commentaires = lambda t: [l for l in t.splitlines() if l.lstrip().startswith("#")]
    verifier(commentaires(adapte) == commentaires(source),
             "adapter_config : aucun commentaire perdu")
    # 3 ou 4 lignes selon que l'acces distant du config.yaml d'origine est
    # actif ou non (il ne l'est pas dans le paquet autonome) : jamais d'autres.
    changees = [b for a, b in zip(source.splitlines(), adapte.splitlines()) if a != b]
    verifier(len(source.splitlines()) == len(adapte.splitlines())
             and 3 <= len(changees) <= 4
             and all(b.strip().startswith(("port:", "actif:", "utilisateurs_autorises:"))
                     for b in changees),
             f"adapter_config : {len(changees)} lignes changees, ports et acces distant seulement")
    try:
        mod_profils.adapter_config("general:\n  devise: EUR\n", 1, 2, [])
        verifier(False, "config.yaml incomplet aurait du etre refuse")
    except mod_profils.ErreurProfil:
        verifier(True, "config.yaml sans les reglages attendus : profil refuse")

    # Creation reelle
    p1 = mod_profils.creer("Marie Test", ["marie@github"])
    verifier(p1.cle == "marie_test" and p1.chemin_config.exists()
             and p1.chemin_regles.exists() and p1.chemin_db.exists(),
             "profil cree : config, regles et base en place")
    verifier((p1.port_web, p1.port_distant, p1.port_tailscale) == (8775, 8776, 10001),
             f"premiere tranche de ports ({p1.port_web}/{p1.port_distant}/{p1.port_tailscale})")
    cfg1 = configuration.charger(p1.chemin_config, p1.chemin_regles)
    verifier(int(cfg1.web["port"]) == 8775 and cfg1.acces_distant["actif"] is True
             and cfg1.acces_distant["utilisateurs_autorises"] == ["marie@github"],
             "configuration du profil rechargee telle quelle")

    # Tout ce que BudgetBot ecrit reste dans le dossier du profil
    for libelle, produit in (("depot", configuration.dossier_imports(p1.chemin_db)),
                             ("rapports", configuration.dossier_rapports(p1.chemin_db)),
                             ("modele", configuration.chemin_modele(p1.chemin_db)),
                             ("journal", p1.chemin_journal)):
        verifier(Path(produit).is_relative_to(p1.dossier),
                 f"{libelle} du profil ecrit sous {p1.cle}/")
    verifier(configuration.dossier_imports(configuration.CHEMIN_DB) == DOSSIER_IMPORTS,
             "la base principale garde data/incoming")
    verifier(configuration.dossier_imports(p1.chemin_db) != DOSSIER_IMPORTS,
             "un profil ne partage pas le depot du profil principal")

    # Une base neuve : aucune transaction d'une autre personne
    conn_p1 = stockage.connexion(p1.chemin_db)
    verifier(conn_p1.execute("SELECT COUNT(*) n FROM transactions").fetchone()["n"] == 0,
             "base du profil vide a la creation")
    conn_p1.close()
    app_p1 = web.creer_app(cfg1, p1.chemin_db)
    page_p1 = app_p1.test_client().get("/importer").get_data(as_text=True)
    verifier("data/incoming" not in page_p1,
             "l'onglet Importer du profil ne montre pas data/incoming")

    # Doublon refuse
    try:
        mod_profils.creer("marie test", ["marie@github"])
        verifier(False, "profil en double aurait du etre refuse")
    except mod_profils.ErreurProfil:
        verifier(True, "profil deja existant : creation refusee")

    # Sans identite Tailscale : acces distant desactive, jamais "tout le tailnet"
    p2 = mod_profils.creer("Paul Test")
    cfg2 = configuration.charger(p2.chemin_config, p2.chemin_regles)
    verifier(cfg2.acces_distant["actif"] is False
             and cfg2.acces_distant["utilisateurs_autorises"] == [],
             "sans identite Tailscale : acces distant desactive")
    verifier({p2.port_web, p2.port_distant, p2.port_tailscale}
             .isdisjoint({p1.port_web, p1.port_distant, p1.port_tailscale,
                          mod_profils.PORT_WEB_PRINCIPAL,
                          mod_profils.PORT_DISTANT_PRINCIPAL,
                          mod_profils.PORT_TAILSCALE_PRINCIPAL}),
             f"deuxieme profil sur des ports libres ({p2.port_web}/{p2.port_distant})")
    verifier(mod_profils.collisions_de_ports() == [], "aucun conflit de ports")
    verifier([p.cle for p in mod_profils.lister()]
             == ["principal", "marie_test", "paul_test"],
             "lister() : principal puis les autres")
    verifier(mod_profils.trouver("paul_test").nom == "Paul Test"
             and mod_profils.trouver("moi").principal,
             "trouver() par cle et alias du profil principal")
    try:
        mod_profils.trouver("inconnu")
        verifier(False, "profil inconnu aurait du lever")
    except mod_profils.ErreurProfil:
        verifier(True, "profil inconnu : message explicite")

    # Suppression = mise de cote, jamais un effacement
    base_avant = p2.chemin_db.read_bytes()
    mis_de_cote = mod_profils.supprimer("paul_test")
    verifier(not p2.dossier.exists() and mis_de_cote.exists()
             and (mis_de_cote / "data" / "budgetbot.db").read_bytes() == base_avant,
             "profil mis de cote : les transactions sont conservees")
    try:
        mod_profils.supprimer("principal")
        verifier(False, "le profil principal aurait du etre protege")
    except mod_profils.ErreurProfil:
        verifier(True, "profil principal non supprimable")
finally:
    mod_profils.DOSSIER_PROFILS = _vrais_profils

verifier(mod_profils.DOSSIER_PROFILS == _vrais_profils,
         "le vrai dossier profils/ n'a pas ete touche")

print()
print("=== 23. Bilan anonymise depuis l'interface ===")
# Base des totaux : elle a des donnees (db a ete videe par reinitialiser).
page_bilan = ct.get("/rapport/tout").get_data(as_text=True)
verifier("/rapport/tout/fichier-anonyme" in page_bilan
         and "Télécharger anonymisé" in page_bilan,
         "bouton Telecharger anonymise sur la page Bilan")
conn_an = stockage.connexion(db_t)
grosses_an = mod_budget.plus_grosses_depenses(
    conn_an, mod_budget.construire_periode(conn_an, "tout").mois,
    int(cfg_t.rapport.get("top_transactions", 8)),
    exclure=tuple(cfg_t.categories_hors_totaux()))
conn_an.close()
verifier(len(grosses_an) >= 2, f"jeu d'essai : {len(grosses_an)} depenses a masquer")

# Ordre volontaire : le bilan normal d'abord, pour qu'un cache aux vrais
# libelles existe AVANT la demande anonymisee.
ct.get("/rapport/tout/fichier")
r_an = ct.get("/rapport/tout/fichier-anonyme")
dispo_an = r_an.headers.get("Content-Disposition", "")
corps_an = _re.sub(r"data:image/png;base64,[A-Za-z0-9+/=]+", "",
                   r_an.get_data(as_text=True))
verifier(r_an.status_code == 200 and "attachment" in dispo_an
         and "bilan_tout_anonymise.html" in dispo_an,
         "telechargement anonymise : piece jointe bilan_<periode>_anonymise.html")
fuites_an = [t["libelle"] for t in grosses_an
             if t["libelle"] in corps_an or _html_mod.escape(t["libelle"]) in corps_an]
verifier(grosses_an and not fuites_an,
         f"aucun des {len(grosses_an)} libelles reels dans le bilan anonymise"
         + (f" ({len(fuites_an)} fuite(s))" if fuites_an else ""))
verifier(corps_an.count("<td>Libellé masqué ") == len(grosses_an),
         "une cellule pseudonymisee par depense listee")

corps_norm = ct.get("/rapport/tout/fichier").get_data(as_text=True)
verifier(all(_html_mod.escape(t["libelle"]) in corps_norm for t in grosses_an)
         and "Version anonymisée" not in corps_norm,
         "apres un export anonymise, le bilan normal garde ses vrais libelles")
contenu_bilan = ct.get("/rapport/tout/contenu").get_data(as_text=True)
verifier("Version anonymisée" not in contenu_bilan
         and _html_mod.escape(grosses_an[0]["libelle"]) in contenu_bilan,
         "le bilan affiche a l'ecran n'est pas remplace par la version anonymisee")
verifier(ct.get("/rapport/pasunmois/fichier-anonyme").status_code == 404,
         "periode invalide -> 404")

print()
print("=== 24. Paquet autonome : rien de personnel ===")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "outils"))
import creer_paquet as _paquet

dossier_pq = tmp / "paquet"
cible_pq = ("windows" if (configuration.RACINE / "Installer BudgetBot.bat").exists()
            else "macos" if sys.platform == "darwin" else "linux")
_paquet.copier_code(dossier_pq, cible_pq)
cfg_pq = configuration.charger(dossier_pq / "config" / "config.yaml",
                               dossier_pq / "config" / "rules.yaml")
verifier(cfg_pq.acces_distant["actif"] is False
         and cfg_pq.acces_distant["utilisateurs_autorises"] == [],
         "paquet : acces distant desactive, aucune identite Tailscale")
verifier(int(cfg_pq.web["port"]) == 8765 and cfg_pq.web["host"] == "127.0.0.1",
         "paquet : configuration par defaut valide, ecoute locale uniquement")
verifier(not (dossier_pq / "config" / "personnalisation.yaml").exists(),
         "paquet : pas tes reglages (personnalisation.yaml)")
verifier(sorted(p.name for p in (dossier_pq / "data").iterdir()) == ["LISEZ-MOI.txt"],
         "paquet : dossier data vide (hors LISEZ-MOI)")
for lanceur in (_paquet.LANCEURS if cible_pq == "windows" else []):
    octets_lanceur = (dossier_pq / lanceur).read_bytes()
    verifier(octets_lanceur.isascii() and b"\r\n" in octets_lanceur
             and b"\n" not in octets_lanceur.replace(b"\r\n", b""),
             f"{lanceur} : ASCII et fins de ligne Windows")
# Arbre seul : les libelles de la base locale sont testes juste apres, avec un
# libelle factice (une base de demo contient ceux de demo.py).
_vraies_signatures = _paquet._signatures_reelles
_paquet._signatures_reelles = lambda: set()
try:
    verifier(_paquet.verifier(dossier_pq) == [], "paquet propre : aucune alerte")
finally:
    _paquet._signatures_reelles = _vraies_signatures

# Ce que la verification doit attraper
(dossier_pq / "data" / "budgetbot.db").write_bytes(b"x")
(dossier_pq / "config" / "personnalisation.yaml").write_text("budgets: {}\n", encoding="utf-8")
(dossier_pq / "data" / "incoming").mkdir()
(dossier_pq / "data" / "incoming" / "releve.csv").write_text("a;b\n", encoding="utf-8")
identite_pq = sorted(_paquet._identites(), key=len)[-1]
(dossier_pq / "outils" / "note.txt").write_text(f"contact : {identite_pq}\n", encoding="utf-8")
_vraies_signatures = _paquet._signatures_reelles
_paquet._signatures_reelles = lambda: {"BOULANGERIE DU MOULIN TEST"}
(dossier_pq / "outils" / "exemple.py").write_text(
    "# CB BOULANGERIE DU MOULIN TEST 12/03\n", encoding="utf-8")
try:
    alertes_pq = _paquet.verifier(dossier_pq)
finally:
    _paquet._signatures_reelles = _vraies_signatures
for motif, libelle in (("budgetbot.db", "base de donnees"),
                       ("personnalisation.yaml", "reglages personnels"),
                       ("releve.csv", "releve CSV"),
                       ("identité personnelle dans outils/note.txt", "identite"),
                       ("libellé de tes opérations dans outils/exemple.py", "libelle reel")):
    verifier(any(motif in a for a in alertes_pq), f"verification : {libelle} detecte(e)")
verifier(not any("BOULANGERIE DU MOULIN" in a or identite_pq in a for a in alertes_pq),
         "les alertes ne recopient ni le libelle ni l'identite en clair")

print()
print("=== 25. QR code et acces depuis le telephone ===")
from budgetbot import acces_mobile, qr as mod_qr, tailscale as mod_ts

verifier([mod_qr.capacite(v) for v in range(1, 11)]
         == [14, 26, 42, 62, 84, 106, 122, 152, 180, 213],
         "QR : capacites de la norme (niveau M, versions 1 a 10)")


def _relire_qr(code):
    """Relit la matrice : format (BCH), masque, zigzag, syndromes RS, mode octet."""
    m = code.modules
    n = len(m)
    version = (n - 17) // 4
    bits_fmt = sum(int(m[i][8]) << i for i in range(6)) | int(m[7][8]) << 6 \
        | int(m[8][8]) << 7 | int(m[8][7]) << 8 \
        | sum(int(m[8][14 - i]) << i for i in range(9, 15))
    masque = next(k for k in range(8) if mod_qr.bits_format(k) == bits_fmt)
    construction = mod_qr._Construction(version)
    construction.motifs_fixes()
    test_masque = mod_qr._MASQUES[masque]
    bits = [int(m[y][x]) ^ int(test_masque(x, y)) for x, y in construction.ordre_zigzag()]
    total = mod_qr.modules_bruts(version) // 8
    codes = [int("".join(map(str, bits[i * 8:i * 8 + 8])), 2) for i in range(total)]
    nb_blocs, ecc = mod_qr._NB_BLOCS[version], mod_qr._CORRECTION_PAR_BLOC[version]
    nb_courts, court = nb_blocs - total % nb_blocs, total // nb_blocs - ecc
    longueurs = [court + (0 if b < nb_courts else 1) for b in range(nb_blocs)]
    blocs, k = [[] for _ in range(nb_blocs)], 0
    for i in range(court + 1):
        for b in range(nb_blocs):
            if i < longueurs[b]:
                blocs[b].append(codes[k])
                k += 1
    for i in range(ecc):
        for b in range(nb_blocs):
            blocs[b].append(codes[k])
            k += 1
    for bloc in blocs:                       # le mot de code s'annule en alpha^j
        racine = 1
        for _ in range(ecc):
            s = 0
            for coef in bloc:
                s = mod_qr._gf_mul(s, racine) ^ coef
            if s:
                return None
            racine = mod_qr._gf_mul(racine, 2)
    flux = "".join(f"{o:08b}" for b, bloc in enumerate(blocs) for o in bloc[:longueurs[b]])
    largeur = 8 if version < 10 else 16
    longueur = int(flux[4:4 + largeur], 2)
    debut = 4 + largeur
    return bytes(int(flux[debut + 8 * i:debut + 8 * i + 8], 2)
                 for i in range(longueur)).decode("utf-8")


for texte_qr in ("https://pc-exemple.tail0000.ts.net/", "Zoé ✓",
                 "https://pc-exemple.tail0000.ts.net:10001/" + "x" * 150):
    code_qr = mod_qr.encoder(texte_qr)
    verifier(_relire_qr(code_qr) == texte_qr,
             f"QR v{code_qr.version} relu a l'identique ({len(texte_qr)} caracteres)")
svg_qr = mod_qr.svg("https://pc-exemple.tail0000.ts.net/")
verifier(svg_qr.startswith("<svg") and "fill=\"#ffffff\"" in svg_qr,
         "QR en SVG, fond blanc impose (lisible en theme sombre)")
try:
    mod_qr.encoder("x" * 300)
    verifier(False, "texte trop long aurait du etre refuse")
except mod_qr.ErreurQR:
    verifier(True, "texte trop long pour un QR : erreur claire")

# Acces mobile, avec un Tailscale simule (rien n'est publie pour de vrai)
dossier_m = tmp / "mobile" / "config"
dossier_m.mkdir(parents=True)
from budgetbot import profils as _profils_m
(dossier_m / "config.yaml").write_text(_profils_m.adapter_config(
    (configuration.DOSSIER_CONFIG / "config.yaml").read_text(encoding="utf-8"),
    8765, 8766, []), encoding="utf-8")
_shutil.copy(configuration.DOSSIER_CONFIG / "rules.yaml", dossier_m / "rules.yaml")
cfg_m = configuration.charger(dossier_m / "config.yaml", dossier_m / "rules.yaml")

FAUX_STATUT = {"BackendState": "Running",
               "Self": {"DNSName": "pc-exemple.tail0000.ts.net.", "UserID": 42},
               "User": {"42": {"LoginName": "camille@example.com"}},
               "CertDomains": ["pc-exemple.tail0000.ts.net"],
               "CurrentTailnet": {"Name": "camille.example"}}
publies_m, retraits_m = [], []
_vrais_ts = {nom: getattr(mod_ts, nom) for nom in
             ("executable", "statut", "publications", "publier", "retirer")}


class _Resultat:
    def __init__(self, code=0, sortie=""):
        self.returncode, self.stdout, self.stderr = code, sortie, sortie


def _simuler(statut=None, installe=True, echec_publication=False, autres=()):
    mod_ts.executable = lambda: r"C:\faux\tailscale.exe" if installe else None
    mod_ts.statut = lambda: dict(FAUX_STATUT, **(statut or {}))
    mod_ts.publications = lambda: sorted(list(autres) + publies_m)
    mod_ts.publier = lambda https, local: (
        _Resultat(1, "serve: HTTPS indisponible") if echec_publication
        else (publies_m.append((https, local)) or _Resultat()))
    mod_ts.retirer = lambda https: (
        retraits_m.append(https),
        publies_m.__setitem__(slice(None), [p for p in publies_m if p[0] != https]),
        _Resultat())[-1]


try:
    for reglage, attendu, libelle in (
            (dict(installe=False), acces_mobile.LIEN_TELECHARGEMENT, "Tailscale absent"),
            (dict(statut={"BackendState": "Stopped"}), "pas connecté", "Tailscale deconnecte"),
            (dict(statut={"CertDomains": []}), acces_mobile.LIEN_HTTPS, "HTTPS desactive")):
        _simuler(**reglage)
        try:
            acces_mobile.activer(cfg_m)
            verifier(False, f"{libelle} : activation aurait du etre refusee")
        except acces_mobile.ErreurAcces as exc:
            verifier(attendu in (exc.lien or "") or attendu in str(exc),
                     f"{libelle} : refus avec la marche a suivre")
    verifier(not cfg_m.acces_distant.get("actif") and not publies_m,
             "apres ces refus : rien n'a ete modifie")

    _simuler(echec_publication=True)
    try:
        acces_mobile.activer(cfg_m)
        verifier(False, "publication refusee : aurait du lever")
    except acces_mobile.ErreurAcces:
        cfg_m.recharger_si_modifie(forcer=True)
        verifier(not cfg_m.acces_distant.get("actif"),
                 "publication refusee : configuration remise en etat (pas de demi-activation)")

    _simuler()
    plan_m = acces_mobile.activer(cfg_m, simulation=True)
    verifier(plan_m.port_https == 443 and not publies_m
             and not cfg_m.acces_distant.get("actif"),
             "simulation : port 443 prevu, rien de modifie")
    etat_m = acces_mobile.activer(cfg_m)
    verifier(publies_m == [(443, 8766)], "publication tailscale serve --https=443 -> 8766")
    verifier(cfg_m.acces_distant.get("actif") is True
             and cfg_m.acces_distant.get("utilisateurs_autorises") == ["camille@example.com"],
             "acces distant active pour la SEULE identite de ce PC")
    verifier(etat_m.operationnel and etat_m.adresse == "https://pc-exemple.tail0000.ts.net/",
             "adresse sans numero de port (443)")
    acces_mobile.activer(cfg_m)
    verifier(publies_m == [(443, 8766)], "deuxieme activation : rien en double")

    app_m = web.creer_app(cfg_m, tmp / "mobile" / "budgetbot.db")
    page_m = app_m.test_client().get("/mobile").get_data(as_text=True)
    verifier("<svg" in page_m and "https://pc-exemple.tail0000.ts.net/" in page_m
             and "camille@example.com" in page_m,
             "page /mobile : code a scanner, adresse et identite autorisee")

    acces_mobile.desactiver(cfg_m)
    verifier(retraits_m == [443] and not publies_m
             and not cfg_m.acces_distant.get("actif")
             and cfg_m.acces_distant.get("utilisateurs_autorises") == [],
             "desactivation : publication retiree, port ferme, identites effacees")
    page_m = app_m.test_client().get("/mobile").get_data(as_text=True)
    verifier("<svg" not in page_m and "Acces mobile" in page_m,
             "page /mobile inactive : explique comment activer")

    _simuler(autres=[(443, 8393), (10000, 8000)])
    verifier(acces_mobile.activer(cfg_m, simulation=True).port_https == 10001,
             "443 et 10000 deja pris par d'autres services : port suivant libre")
finally:
    for nom, fonction in _vrais_ts.items():
        setattr(mod_ts, nom, fonction)

print()
print("=== 26. Copie hors ligne sur le telephone ===")
copie_ = lambda chemin: ct.get(chemin).headers.get("X-BudgetBot-Copie")
verifier(cfg_t.copie_hors_ligne is False and copie_("/") == "purger",
         "par defaut : aucune copie, et ordre d'effacer celle d'un appareil")
r_cp = ct.post("/reglages", data={"action": "mobile", "copie_hors_ligne": "on"})
verifier(r_cp.status_code == 302 and cfg_t.copie_hors_ligne is True,
         "Reglages : copie hors ligne activee et enregistree")
for chemin_cp, attendu_cp in (("/?periode=tout", "oui"),
                              ("/categorie/alimentation?periode=tout", "oui"),
                              ("/rapport/tout", "oui"), ("/rapport/tout/contenu", "oui"),
                              ("/importer", "non"), ("/valider", "non"),
                              ("/reglages", "non"), ("/regles", "non"), ("/mobile", "non")):
    verifier(copie_(chemin_cp) == attendu_cp,
             f"copie activee : {chemin_cp} -> {attendu_cp}")
verifier(ct.post("/categorie/alimentation?periode=tout",
                 data={}).headers.get("X-BudgetBot-Copie") in ("non", None),
         "une action (POST) n'est jamais gardee")
accueil_cp = ct.get("/").get_data(as_text=True)
verifier("<!--hors-ligne-->" in accueil_cp, "emplacement du bandeau hors ligne dans les pages")
verifier("<!--copies-->" in ct.get("/hors-ligne").get_data(as_text=True),
         "page injoignable : emplacement de la liste des copies")
sw_cp = ct.get("/sw.js").get_data(as_text=True)
verifier("X-BudgetBot-Copie" in sw_cp and "k !== VERSION && k !== DONNEES" in sw_cp,
         "service worker : suit la politique du serveur, copie conservee aux mises a jour")
ct.post("/reglages", data={"action": "mobile"})
verifier(cfg_t.copie_hors_ligne is False and copie_("/?periode=tout") == "purger",
         "Reglages : desactivee -> chaque appareil efface sa copie")
perso_cp = cfg_t.chemin_perso.read_text(encoding="utf-8")
cfg_t.chemin_perso.write_text(perso_cp.replace("copie_hors_ligne: false",
                                               "copie_hors_ligne: oui"), encoding="utf-8")
try:
    configuration.charger(cfg_t.chemin_config, cfg_t.chemin_regles, cfg_t.chemin_perso)
    verifier(False, "valeur non booleenne aurait du etre refusee")
except configuration.ErreurConfig:
    verifier(True, "copie_hors_ligne non booleen : configuration refusee")
finally:
    cfg_t.chemin_perso.write_text(perso_cp, encoding="utf-8")

_essai_sw = Path(__file__).resolve().parent / "essai_hors_ligne.py"
if _essai_sw.exists() and _shutil.which("node"):
    import subprocess as _sp
    r_sw = _sp.run([sys.executable, "-s", str(_essai_sw)], capture_output=True, text=True,
                   encoding="utf-8", errors="replace", timeout=600)
    verifier(r_sw.returncode == 0 and "tout passe" in r_sw.stdout,
             "service worker reel (Node) : garder, afficher hors ligne, effacer")
    if r_sw.returncode != 0:
        print(r_sw.stdout[-2000:] + r_sw.stderr[-1000:])
else:
    print("  (Node.js absent : essai du service worker ignore)")

print()
print("=== 27. Budgets par periode (changer 2027 ne reecrit pas 2026) ===")
import json as _json_g
import re as _re_g
from budgetbot import reglages as _reglages_g
dossier_g = tmp / "config_graphes"
dossier_g.mkdir()
_shutil.copy(configuration.DOSSIER_CONFIG / "rules.yaml", dossier_g / "rules.yaml")
(dossier_g / "config.yaml").write_text(
    (configuration.DOSSIER_CONFIG / "config.yaml").read_text(encoding="utf-8"), encoding="utf-8")
cfg_g = configuration.charger(dossier_g / "config.yaml", dossier_g / "rules.yaml")
db_g = tmp / f"graphes_{tmp.name}.db"
conn_g = stockage.connexion(db_g)
imp_g = stockage.enregistrer_import(conn_g, "g.csv", "g", 0, None, None)
stockage.inserer_transactions(conn_g, [
    _tt("v26", -150.0, "loisirs", "AGENCE DE VOYAGE", date_op="2026-05-12"),
    _tt("v27", -150.0, "loisirs", "AGENCE DE VOYAGE", date_op="2027-02-03"),
    _tt("c26", -40.0, "alimentation", "MARCHE", date_op="2026-05-20"),
    _tt("c26b", -60.0, "alimentation", "MARCHE", date_op="2026-07-02"),
    _tt("p1", -0.10, "divers", "FRAIS MINUSCULES", date_op="2026-07-05"),
    _tt("p2", -5.0, "divers", "PETIT ACHAT", date_op="2026-07-06"),
    _tt("p3", -2000.0, "logement", "LOYER ANNUEL", date_op="2026-07-07"),
    _tt("p4", -500.0, "shopping", "ORDINATEUR", date_op="2026-07-08"),
    _tt("r1", 1000.0, "revenus", "SALAIRE", date_op="2026-07-01"),
    _tt("r0", 800.0, "revenus", "SALAIRE", date_op="2026-05-01"),
], imp_g)

_reglages_g.modifier_categories(cfg_g, {"loisirs": {"budget": "200"}}, "toujours", "2026-10")
mai_26 = [l for l in mod_budget.analyser_mois(conn_g, cfg_g, "2026-05").lignes
          if l.categorie == "loisirs"][0]
verifier(mai_26.budget == 200.0 and mai_26.statut == "ok",
         "mai 2026 : 150 sur un budget de 200 -> dans les cordes")
n_g = _reglages_g.modifier_categories(cfg_g, {"loisirs": {"budget": "100"}}, "2027-01", "2027-01")
mai_26 = [l for l in mod_budget.analyser_mois(conn_g, cfg_g, "2026-05").lignes
          if l.categorie == "loisirs"][0]
fev_27 = [l for l in mod_budget.analyser_mois(conn_g, cfg_g, "2027-02").lignes
          if l.categorie == "loisirs"][0]
verifier(n_g == 1 and mai_26.budget == 200.0 and mai_26.statut == "ok",
         "budget passe a 100 en 2027 : mai 2026 garde 200 et reste dans les cordes")
verifier(fev_27.budget == 100.0 and fev_27.statut == "alerte",
         "fevrier 2027 : 150 sur 100 -> alerte")
ligne_annee = lambda code, cat: [l for l in mod_budget.analyser_periode(
    conn_g, cfg_g, mod_budget.construire_periode(conn_g, code)).lignes if l.categorie == cat][0]
verifier(ligne_annee("2026", "loisirs").budget == 200.0 * len(
    mod_budget.construire_periode(conn_g, "2026").mois),
    "annee 2026 : 200 par mois couvert")
verifier(ligne_annee("2027", "loisirs").budget == 100.0, "annee 2027 : 100 par mois couvert")
nb_26 = len(mod_budget.construire_periode(conn_g, "2026").mois)
verifier(ligne_annee("tout", "loisirs").budget == 200.0 * nb_26 + 100.0,
         "depuis le debut : chaque mois avec SON budget (somme)")
verifier(cfg_g.historique_budget("loisirs") == [(None, 200.0), ("2027-01", 100.0)],
         "historique : 200 au depart, 100 des janvier 2027")
n_g = _reglages_g.modifier_categories(
    cfg_g, {"loisirs": {"budget": "100", "libelle": "Loisirs et voyages"}}, "toujours", "2027-03")
verifier(n_g == 1 and cfg_g.historique_budget("loisirs")[1:] == [("2027-01", 100.0)],
         "budget non touche (valeur affichee) : historique conserve, meme avec « toujours »")
_reglages_g.modifier_categories(cfg_g, {"loisirs": {"budget": "120"}}, "2026-06", "2026-10")
verifier(cfg_g.budget_mensuel("loisirs", "2026-05") == 200.0
         and cfg_g.budget_mensuel("loisirs", "2026-08") == 120.0
         and cfg_g.budget_mensuel("loisirs", "2027-02") == 100.0,
         "changement intercale : avant, pendant et apres gardent chacun leur montant")
_reglages_g.modifier_categories(cfg_g, {"loisirs": {"budget": "90"}}, "toujours", "2026-10")
verifier(cfg_g.budget_mensuel("loisirs", "2026-05") == 90.0
         and cfg_g.budget_mensuel("loisirs", "2027-02") == 90.0
         and cfg_g.historique_budget("loisirs") == [],
         "« pour tous les mois » : meme montant partout, historique efface")
try:
    _reglages_g.modifier_categories(cfg_g, {"loisirs": {"budget": "80"}}, "2026-13", "2026-10")
    verifier(False, "mois d'application invalide aurait du etre refuse")
except _reglages_g.ErreurReglage:
    verifier(True, "mois d'application invalide : refuse")
for contenu_g, libelle_g in (("budgets_dates:\n  loisirs:\n    2026-13: 10\n", "mois invalide"),
                             ("budgets_dates:\n  inconnue:\n    2026-01: 10\n", "categorie inconnue"),
                             ("budgets_dates:\n  loisirs:\n    2026-01: -5\n", "montant negatif")):
    (dossier_g / "essai_perso.yaml").write_text(contenu_g, encoding="utf-8")
    try:
        configuration.charger(dossier_g / "config.yaml", dossier_g / "rules.yaml",
                              dossier_g / "essai_perso.yaml")
        verifier(False, f"budgets_dates ({libelle_g}) aurait du etre refuse")
    except configuration.ErreurConfig:
        verifier(True, f"budgets_dates, {libelle_g} : configuration refusee")

app_g = web.creer_app(cfg_g, db_g)
cg = app_g.test_client()
page_rg = cg.get("/reglages").get_data(as_text=True)
verifier("name='a_partir_de'" in page_rg and "pour tous les mois, passés compris" in page_rg,
         "Reglages : choix du mois d'application des budgets")
r_g = cg.post("/reglages", data={"action": "categories", "a_partir_de": "2030-01",
                                 "budget__alimentation": "321"})
verifier(r_g.status_code == 302 and cfg_g.budget_mensuel("alimentation", "2030-02") == 321.0
         and cfg_g.budget_mensuel("alimentation", "2026-05") != 321.0,
         "Reglages (formulaire) : budget a partir de janvier 2030, le passe intact")
verifier("dès janvier 2030" in cg.get("/reglages").get_data(as_text=True),
         "Reglages : l'historique du budget est affiche")

print()
print("=== 28. Plus grosses depenses : les plus grosses, pas les plus petites ===")
grosses_g = mod_budget.plus_grosses_depenses(conn_g, ["2026-07"], 8,
                                             exclure=tuple(cfg_g.categories_hors_totaux()))
verifier([round(r["montant"], 2) for r in grosses_g] == [2000.0, 500.0, 60.0, 5.0, 0.1],
         f"ordre decroissant : {[round(r['montant'], 2) for r in grosses_g]}")
verifier(mod_budget.plus_grosses_depenses(conn_g, ["2026-07"], 2,
                                          exclure=tuple(cfg_g.categories_hors_totaux()))[1]["montant"] == 500.0,
         "avec une limite, ce sont les plus grosses qui restent")

print()
print("=== 29. Evolution par mois (graphique interactif) ===")
ev_g = mod_budget.evolution_mensuelle(conn_g, cfg_g, mod_budget.construire_periode(conn_g, "tout"))
verifier(ev_g["mois"] == mod_budget.mois_entre("2026-05", "2027-02") and len(ev_g["mois"]) == 10,
         "tous les mois de la fenetre, trous compris")
serie_loisirs = [s for s in ev_g["series"] if s["cle"] == "loisirs"][0]
verifier(serie_loisirs["valeurs"][0] == 150.0 and serie_loisirs["valeurs"][1] is None
         and serie_loisirs["valeurs"][-1] == 150.0,
         "mois sans aucune operation : None (la courbe s'interrompt, pas de faux zero)")
verifier([s["total"] for s in ev_g["series"]] == sorted((s["total"] for s in ev_g["series"]),
                                                       reverse=True)
         and all(s["type"] in ("depense", "epargne") for s in ev_g["series"]),
         "series de depense/epargne, triees par total")
verifier(ev_g["etiquettes"][0] == "mai 26" and ev_g["libelles"][0] == "mai 2026",
         "etiquettes courtes avec l'annee quand la fenetre en couvre plusieurs")
cg.post("/reglages", data={"action": "ajouter", "libelle": "</script><img src=x onerror=alert(1)>",
                           "type": "depense", "budget": ""})
cle_xss = [c for c in cfg_g.categories if c not in ("loisirs",) and "script" in c][0]
stockage.inserer_transactions(conn_g, [_tt("x1", -12.0, cle_xss, "TEST", date_op="2026-07-09")],
                              imp_g)
accueil_g = cg.get("/?periode=2026").get_data(as_text=True)
verifier("data-graphe='evolution'" in accueil_g and "Valeurs exactes" in accueil_g,
         "accueil : graphique + tableau des valeurs exactes")
json_g = accueil_g.split("class='donnees-graphe'>")[1].split("</script>")[0]
verifier("<" not in json_g and ">" not in json_g,
         "libelle hostile : rien dans les donnees du graphique ne peut fermer la balise")
verifier(any(s["libelle"] == "</script><img src=x onerror=alert(1)>"
             for s in _json_g.loads(json_g)["series"]),
         "libelle hostile : restitue tel quel par JSON.parse (affiche en texte)")
verifier("<img src=x" not in accueil_g, "libelle hostile : jamais injecte en HTML")
verifier("data-graphe='evolution'" in cg.get("/rapport/2026").get_data(as_text=True),
         "bilan : meme graphique au-dessus du rapport")

print()
print("=== 30. Comparer deux periodes, onglets ===")
page_cmp = cg.get("/comparer?a=2026-05&b=2026-07").get_data(as_text=True)
cmp_g = mod_budget.comparer_periodes(conn_g, cfg_g, "2026-05", "2026-07")
ali_cmp = [l for l in cmp_g["lignes"] if l["cle"] == "alimentation"][0]
verifier(ali_cmp["a"] == -40.0 and ali_cmp["b"] == -60.0 and ali_cmp["ecart"] == -20.0,
         "alimentation : -40 puis -60, ecart B - A = -20 (20 de plus depenses)")
verifier(cmp_g["a"]["totaux"]["revenus"] == 800.0 and cmp_g["ecarts"]["revenus"] == 200.0,
         "tuiles : revenus 800 puis 1000, ecart +200")
verifier(not any(l["type"] == "transfert" for l in cmp_g["lignes"]),
         "virements internes exclus de la comparaison")
verifier("data-graphe='comparaison'" in page_cmp and "Écart (B − A)" in page_cmp
         and "-20,00 EUR" in page_cmp,
         "page Comparer : graphique, tableau et ecarts")
verifier("<option value='2026-05' selected>" in page_cmp
         and "<option value='2026-07' selected>" in page_cmp,
         "selecteurs positionnes sur A et B")
verifier("a=2026-07&amp;b=2026-05" in page_cmp or "a=2026-07&b=2026-05" in page_cmp,
         "bouton Inverser")
verifier(cg.get("/comparer?a=tout&b=<x>").status_code == 200,
         "parametres invalides : valeurs par defaut, pas d'erreur")
verifier("Comparer avec" in cg.get("/?periode=2026-07").get_data(as_text=True),
         "accueil (vue mois) : lien Comparer avec le mois precedent")
nav_g = _re_g.findall(r">([^<]+)</a>", accueil_g.split("<nav>")[1].split("</nav>")[0])
verifier(nav_g[-2:] == ["Importer", "Réglages"] and "Comparer" in nav_g,
         f"onglets : Importer juste avant Reglages, Comparer present ({nav_g})")
conn_g.close()

if _shutil.which("node"):
    import subprocess as _sp_g
    script_g = tmp / "script_graphes.js"
    script_g.write_text(cg.get("/script.js").get_data(as_text=True), encoding="utf-8")
    r_node = _sp_g.run(["node", "-e", "new Function(require('fs').readFileSync(process.argv[1],"
                        " 'utf8'))", str(script_g)], capture_output=True, text=True)
    verifier(r_node.returncode == 0, "script.js (graphiques) : syntaxe JavaScript valide")

print()
print("=== 31. Budgets par periode : cas limites (revue) ===")
conn_g = stockage.connexion(db_g)
cle_sorties = _reglages_g.ajouter_categorie(cfg_g, "Sorties du soir", "depense", "")
stockage.inserer_transactions(conn_g, [
    _tt("s1", -90.0, cle_sorties, "BAR", date_op="2026-05-15"),
    _tt("s2", -90.0, cle_sorties, "BAR", date_op="2026-07-15"),
], imp_g)
_reglages_g.modifier_categories(cfg_g, {cle_sorties: {"budget": "100"}}, "2026-07", "2026-07",
                                budgets_touches={cle_sorties})
ligne_s = [l for l in mod_budget.analyser_periode(
    conn_g, cfg_g, mod_budget.construire_periode(conn_g, "2026")).lignes
    if l.categorie == cle_sorties][0]
verifier(ligne_s.budget == 100.0 and ligne_s.couverture == (1, 2)
         and ligne_s.realise == 180.0 and ligne_s.realise_budgete == 90.0
         and ligne_s.statut == "warning",
         "budget cree en cours d'annee : 90 sur 100 pour le seul mois couvert, pas 180 sur 100")
verifier(mod_budget.texte_budget(ligne_s, "EUR") == "100,00 EUR (1/2 mois)"
         and mod_budget.texte_progression(ligne_s, "EUR") == "90,00 EUR sur 100,00 EUR",
         "budget partiel annonce (1/2 mois), progression sur les mois couverts")
verifier("sur 1 mois / 2" in cg.get("/?periode=2026").get_data(as_text=True),
         "accueil : budget partiel signale sous le montant")

# Annuler un changement prevu, sans toucher au passe
_reglages_g.modifier_categories(cfg_g, {"loisirs": {"budget": "300"}}, "toujours", "2026-10")
_reglages_g.modifier_categories(cfg_g, {"loisirs": {"budget": "200"}}, "2026-06", "2026-10",
                                budgets_touches={"loisirs"})
_reglages_g.modifier_categories(cfg_g, {"loisirs": {"budget": "100"}}, "2027-01", "2026-10",
                                budgets_touches={"loisirs"})
r_an = cg.post("/reglages", data={"action": "annuler_budget:loisirs:2027-01"})
verifier(r_an.status_code == 302 and cfg_g.budget_mensuel("loisirs", "2027-02") == 200.0
         and cfg_g.budget_mensuel("loisirs", "2026-05") == 300.0,
         "annuler la baisse prevue de 2027 : 2027 reprend 200, 2026 et avant intacts")
page_ann = cg.get("/reglages").get_data(as_text=True)
verifier("annuler_budget:loisirs:2026-06" in page_ann,
         "Reglages : bouton d'annulation sur chaque changement date")
# Retaper la valeur affichee pour l'appliquer plus tot (champ marque par script.js)
cg.post("/reglages", data={"action": "categories", "a_partir_de": "2026-01",
                           "mois_affiche": "2026-10", "budget__loisirs": "200",
                           "origine__loisirs": "200", "touche__loisirs": "1"})
verifier(cfg_g.budget_mensuel("loisirs", "2026-02") == 200.0
         and cfg_g.budget_mensuel("loisirs", "2025-12") == 300.0,
         "valeur affichee retapee : appliquee des janvier 2026, 2025 garde 300")
# Onglet ouvert le 31 decembre, envoye le 2 janvier
_reglages_g.modifier_categories(cfg_g, {"loisirs": {"budget": "120"}}, "2026-12", "2026-12",
                                budgets_touches={"loisirs"})
_reglages_g.modifier_categories(cfg_g, {"loisirs": {"budget": "100"}}, "2027-01", "2026-12",
                                budgets_touches={"loisirs"})
cg.post("/reglages", data={"action": "categories", "a_partir_de": "2027-01",
                           "mois_affiche": "2026-12", "budget__loisirs": "120",
                           "origine__loisirs": "120", "touche__loisirs": "",
                           "budget__alimentation": "500", "origine__alimentation": "450",
                           "touche__alimentation": ""})
verifier(cfg_g.budget_mensuel("loisirs", "2027-02") == 100.0
         and cfg_g.budget_mensuel("alimentation", "2027-02") == 500.0,
         "formulaire affiche un mois, envoye le suivant : la baisse prevue non touchee survit")

# Fichier modifie a la main avec une structure inattendue
for contenu_m in ("budgets_dates:\n  loisirs: 100\n", "budgets_dates: [1, 2]\n",
                  "mobile: [1]\n"):
    (dossier_g / "essai_perso.yaml").write_text(contenu_m, encoding="utf-8")
    try:
        configuration.charger(dossier_g / "config.yaml", dossier_g / "rules.yaml",
                              dossier_g / "essai_perso.yaml")
        verifier(False, f"structure invalide acceptee : {contenu_m.strip()!r}")
    except configuration.ErreurConfig:
        verifier(True, f"structure invalide -> message clair, pas d'erreur 500 "
                       f"({contenu_m.strip()!r})")
    except Exception as exc_m:  # noqa: BLE001
        verifier(False, f"structure invalide : {type(exc_m).__name__} au lieu d'ErreurConfig")

# Changements dates ecrits dans config.yaml : « pour tous les mois » les neutralise
dossier_y = tmp / "config_dates_yaml"
dossier_y.mkdir()
_shutil.copy(configuration.DOSSIER_CONFIG / "rules.yaml", dossier_y / "rules.yaml")
(dossier_y / "config.yaml").write_text(
    (configuration.DOSSIER_CONFIG / "config.yaml").read_text(encoding="utf-8")
    + "\nbudgets_dates:\n  loisirs:\n    '2027-01': 100\n", encoding="utf-8")
cfg_y = configuration.charger(dossier_y / "config.yaml", dossier_y / "rules.yaml")
verifier(cfg_y.budget_mensuel("loisirs", "2027-02") == 100.0,
         "changement date ecrit dans config.yaml : pris en compte")
_reglages_g.modifier_categories(cfg_y, {"loisirs": {"budget": "90"}}, "toujours", "2026-10",
                                budgets_touches={"loisirs"})
verifier(cfg_y.budget_mensuel("loisirs", "2027-02") == 90.0
         and cfg_y.budget_mensuel("loisirs", "2026-05") == 90.0,
         "« pour tous les mois » neutralise aussi les dates de config.yaml")

# Rapport : la formule annoncee est celle qui est calculee
md_g = mod_rapport.generer(conn_g, cfg_g, "2026", ("md",))["md"].read_text(encoding="utf-8")
verifier("somme des budgets" in md_g and "budget mensuel ×" not in md_g,
         "rapport : « somme des budgets des mois couverts », plus « budget mensuel × N »")

# Releve d'exemple : budgets du mois genere
from budgetbot import demo as _demo_g
_demo_g.generer_csv(tmp / "demo_dates.csv", nb_mois=2, config=cfg_g)
verifier((tmp / "demo_dates.csv").stat().st_size > 1000,
         "releve d'exemple genere avec des budgets dates")
conn_g.close()

print()
print("=== 32. Comparer, periodes et dates : cas limites (revue) ===")
for code_c, attendu_c in (("2026-07", True), ("2026", True), ("tout", True),
                          ("2026-²³", False), ("²²²²", False), ("2026-٠٧", False),
                          ("0999", False), ("1899", False), ("2026-13", False), ("", False)):
    verifier(mod_budget.code_periode_valide(code_c) is attendu_c,
             f"code de periode {code_c!r} -> {attendu_c}")
for url_c in ("/comparer?a=2026-%C2%B2%C2%B3", "/comparer?b=%C2%B2%C2%B2%C2%B2%C2%B2",
              "/?periode=2026-%E2%91%A0%E2%91%A1", "/?periode=%C2%B9%C2%B9%C2%B9%C2%B9",
              "/?periode=0999"):
    verifier(cg.get(url_c).status_code == 200, f"{url_c} : valeurs par defaut, pas d'erreur 500")
verifier(mod_budget.mois_entre("9999-12", "9999-12") == ["9999-12"]
         and mod_budget.mois_entre("2026-11", "2027-02")
         == ["2026-11", "2026-12", "2027-01", "2027-02"]
         and len(mod_budget.mois_entre("2020-01", "9999-12")) == 1200,
         "mois_entre : entiers compares (plus de boucle sans fin apres 9999), resultat borne")

releve_c = tmp / "releve_dates.csv"
releve_c.write_text("Date;Libelle;Montant\n01/07/2026;CB COURSES;-10,00\n"
                    "31/12/9999;CB SANS DATE;-5,00\n02/07/2026;CB PAIN;-2,00\n",
                    encoding="utf-8")
lignes_c, detection_c, _ = ingestion.lire_releve(releve_c, cfg_g)
verifier(len(lignes_c) == 2 and any("date impossible" in a for a in detection_c.avertissements),
         "import : une date 31/12/9999 est ecartee et signalee, jamais en base")

conn_g = stockage.connexion(db_g)
stockage.inserer_transactions(conn_g, [
    _tt("y25a", -70.0, "alimentation", "MARCHE", date_op="2025-05-10"),
    _tt("y25b", -999.0, "alimentation", "MARCHE", date_op="2025-08-10"),
], imp_g)
cmp_y = mod_budget.comparer_periodes(conn_g, cfg_g, "2025", "2026")
ali_y = [l for l in cmp_y["lignes"] if l["cle"] == "alimentation"][0]
verifier(cmp_y["memes_mois"] == ["mai"] and ali_y["a"] == -70.0 and ali_y["b"] == -40.0
         and cmp_y["a"]["libelle"] == "Année 2025 (mêmes mois)",
         "deux annees : comparees sur les seuls mois presents dans les deux (mai)")
page_vide = cg.get("/comparer?a=2026-06&b=2026-07").get_data(as_text=True)
verifier("Aucune opération importée pour" in page_vide and "Juin 2026" in page_vide,
         "periode sans aucune operation : signalee au lieu de 0,00 trompeurs")
verifier("a=2026-05" in cg.get("/?periode=2026-07").get_data(as_text=True).split(
             "Comparer avec")[0].rsplit("href=", 1)[-1],
         "lien « Comparer avec » : vers mai (juin n'a aucune operation)")
conn_g.close()

db_un = tmp / "un_seul_mois.db"
conn_un = stockage.connexion(db_un)
imp_un = stockage.enregistrer_import(conn_un, "u.csv", "u", 0, None, None)
stockage.inserer_transactions(conn_un, [_tt("u1", -5.0, "divers", "X", date_op="2026-07-01")],
                              imp_un)
conn_un.close()
page_un = web.creer_app(cfg_g, db_un).test_client().get("/comparer").get_data(as_text=True)
verifier("Une seule période importée" in page_un and "data-graphe='comparaison'" not in page_un,
         "une seule periode importee : message, pas de comparaison du mois avec lui-meme")

script_c = cg.get("/script.js").get_data(as_text=True)
verifier("Math.max(1, [1, 2, 2.5, 5, 10]" in script_c and "(Math.round(v) || 0)" in script_c,
         "graduations : pas minimal d'un euro, jamais « -0 »")
verifier(script_c.count("indice === null && [") == 2,
         "clavier : apres Echap, la premiere fleche montre le point de depart (2 graphiques)")
verifier("bilans, comparaisons" in cg.get("/reglages").get_data(as_text=True),
         "copie hors ligne : le texte d'accord cite aussi les comparaisons")

print()
print("=== 33. Mois fantome, bilan annuel, graphiques, envois externes (revue) ===")
db_f = tmp / "mois_fantome.db"
conn_f = stockage.connexion(db_f)
imp_f = stockage.enregistrer_import(conn_f, "f.csv", "f", 0, None, None)
stockage.inserer_transactions(conn_f, [
    _tt("f1", -600.0, "alimentation", "MARCHE", date_op="2026-03-10"),
    _tt("f2", -600.0, "alimentation", "MARCHE", date_op="2026-04-10"),
    _tt("f3", -600.0, "alimentation", "MARCHE", date_op="2026-05-10"),
    _tt("f9", -5.0, "divers", "CB FANTOME", date_op="9999-12-31"),
], imp_f)
verifier(stockage.mois_disponibles(conn_f) == ["2026-05", "2026-04", "2026-03"]
         and mod_budget.mois_avec_donnees(conn_f) == ["2026-03", "2026-04", "2026-05"],
         "mois 9999-12 deja en base : absent des listes de mois (plus de periode par defaut fausse)")
verifier(len(stockage.operations_date_impossible(conn_f)) == 1,
         "operation a la date impossible : retrouvee pour etre signalee")
conn_f.close()
cf = web.creer_app(cfg_g, db_f).test_client()
for url_f in ("/", "/comparer", "/categorie/alimentation", "/?periode=tout"):
    verifier(cf.get(url_f).status_code == 200, f"{url_f} : 200 malgre une operation datee 9999")
r_f = cf.get("/rapport")
verifier(r_f.status_code == 302 and r_f.headers["Location"].endswith("/rapport/2026-05"),
         "Bilan : redirige vers le dernier vrai mois, pas vers /rapport/9999-12")
accueil_f = cf.get("/").get_data(as_text=True)
verifier("date impossible" in accueil_f and "9999-12-31" in accueil_f,
         "accueil : l'operation a la date impossible est signalee")
verifier("data-graphe='evolution'" in cf.get("/?periode=tout").get_data(as_text=True),
         "depuis le debut : le graphique d'evolution reste affiche")
r_f = cf.post("/dates-impossibles/supprimer", headers={"Sec-Fetch-Site": "cross-site"})
conn_f = stockage.connexion(db_f)
verifier(r_f.status_code == 403 and len(stockage.operations_date_impossible(conn_f)) == 1,
         "formulaire envoye depuis un autre site : refuse (403), rien supprime")
conn_f.close()
r_f = cf.post("/dates-impossibles/supprimer", headers={"Sec-Fetch-Site": "same-origin"})
conn_f = stockage.connexion(db_f)
verifier(r_f.status_code == 302 and not stockage.operations_date_impossible(conn_f)
         and conn_f.execute("SELECT COUNT(*) n FROM transactions").fetchone()["n"] == 3,
         "« Les supprimer » : seule l'operation a la date impossible disparait")
budget_ali_f = cfg_g.budget_mensuel("alimentation", "2026-03")
r_f = cf.post("/reglages", data={"action": "categories", "budget__alimentation": "1"},
              headers={"Sec-Fetch-Site": "same-site"})
verifier(r_f.status_code == 403
         and cfg_g.budget_mensuel("alimentation", "2026-03") == budget_ali_f,
         "Reglages envoyes depuis un site voisin (autre port) : refuses, budget intact")
verifier(cf.post("/valider", data={}).status_code == 302,
         "sans en-tete Sec-Fetch-Site (ligne de commande, tests) : accepte")
for mois_f, attendu_f in (("2026-07", True), ("9999-12", False), ("1899-12", False),
                          ("2026-07\n", False), ("٢٠٢٦-07", False), ("2026-13", False)):
    verifier(bool(configuration.MOIS_VALIDE.match(mois_f)) is attendu_f,
             f"MOIS_VALIDE {mois_f!r} -> {attendu_f}")

# Bilan HTML d'une annee : les cartes d'alerte s'affichent
md_f = mod_rapport.generer(conn_f, cfg_g, "2026", ("html",))["html"].read_text(encoding="utf-8")
alertes_f = md_f.split("Alertes budgétaires</h2>")[1].split("<h2")[0]
verifier("b-alerte" in alertes_f and "Alimentation" in alertes_f,
         "bilan d'une annee : les depassements sont listes dans « Alertes budgetaires »")

# Mois en cours : signale (valeur partielle), pas pris pour une chute
courant_f = mod_budget.mois_courant()
stockage.inserer_transactions(conn_f, [
    _tt("fc", -50.0, "alimentation", "MARCHE", date_op=f"{courant_f}-05")], imp_f)
ev_f = mod_budget.evolution_mensuelle(conn_f, cfg_g,
                                      mod_budget.construire_periode(conn_f, courant_f[:4]))
verifier(ev_f["en_cours"] == {"mois": courant_f, "jour": 5},
         "graphique : mois en cours signale (operations jusqu'au 5)")
verifier("(au 5)</th>" in cf.get(f"/?periode={courant_f[:4]}").get_data(as_text=True),
         "tableau des valeurs exactes : colonne du mois en cours marquee « (au 5) »")
conn_f.close()

script_f = cg.get("/script.js").get_data(as_text=True)
style_f = cg.get("/style.css").get_data(as_text=True)
verifier("isole(liste, i) ? 'L' + xy" in script_f,
         "mois isole : segment de longueur nulle (un « M » seul n'est jamais peint)")
verifier("entier(-t)" in script_f, "axe vertical gradue en signe bancaire, comme les montants")
verifier("addEventListener('pointercancel', cacher)" in script_f
         and "!zone.contains(e.target)" in script_f,
         "telephone : la bulle se ferme au defilement et au toucher ailleurs")
verifier("bulle.style.left = '0px';" in script_f,
         "bulle mesuree avant d'etre placee (plus de largeur perimee)")
verifier(".avec-lecture .infobulle { display: none !important; }" in style_f
         and "htmlEl('div', 'lecture')" in script_f,
         "telephone : bandeau de lecture au-dessus du graphique au lieu de la bulle")
verifier(".defile-x th { position: static; }" in style_f,
         "tableau des valeurs exactes : en-tetes plus decales sur la premiere ligne")

# Ligne de commande : etat
import contextlib as _ctx_f, io as _io_f
for args_f, code_att_f, texte_att_f in ((["etat", "--mois", "2026"], 2, "Mois invalide"),
                                        (["etat", "--mois", "2026-13"], 2, "Mois invalide"),
                                        (["etat", "--mois", "2026-03"], 0, "Épargne (hors excédent) +0.00")):
    sortie_f = _io_f.StringIO()
    with _ctx_f.redirect_stdout(sortie_f), _ctx_f.redirect_stderr(sortie_f):
        code_f = _cli.main(["--config", str(dossier_g / "config.yaml"),
                            "--regles", str(dossier_g / "rules.yaml"),
                            "--db", str(db_f)] + args_f)
    verifier(code_f == code_att_f and texte_att_f in sortie_f.getvalue()
             and "-0.00" not in sortie_f.getvalue(),
             f"cli {' '.join(args_f)} -> {code_f}, message clair, jamais « -0.00 »")

print()
print("=== 34. Nouvelle version : reprise automatique de l'ancienne ===")
from budgetbot import mise_a_jour as _maj, profils as _profils_m
import hashlib as _hash_m


def _installation_m(dossier_m, ports_m=(8899, 8897), utilisateurs_m=()):
    """Une installation jetable : code (marqueur), config par defaut, data vide."""
    (dossier_m / "budgetbot").mkdir(parents=True)
    (dossier_m / "budgetbot" / "__init__.py").write_text("", encoding="utf-8")
    (dossier_m / "config").mkdir()
    (dossier_m / "data").mkdir()
    _shutil.copy(configuration.DOSSIER_CONFIG / "rules.yaml", dossier_m / "config" / "rules.yaml")
    texte_m = (configuration.DOSSIER_CONFIG / "config.yaml").read_text(encoding="utf-8")
    (dossier_m / "config" / "config.yaml").write_text(
        _profils_m.adapter_config(texte_m, ports_m[0], ports_m[1], list(utilisateurs_m)),
        encoding="utf-8")
    return dossier_m


racine_m = tmp / "maj" / "Telechargements"
ancien_m = _installation_m(racine_m / "BudgetBot-2026-10-04" / "BudgetBot",
                           utilisateurs_m=["ami@example.com"])
nouveau_m = _installation_m(racine_m / "BudgetBot-2026-10-06" / "BudgetBot",
                            ports_m=(8765, 8766))
vide_m = _installation_m(racine_m / "BudgetBot-vide" / "BudgetBot")
stockage.connexion(vide_m / "data" / "budgetbot.db").close()
conn_m = stockage.connexion(ancien_m / "data" / "budgetbot.db")
imp_m = stockage.enregistrer_import(conn_m, "m.csv", "m", 0, None, None)
stockage.inserer_transactions(conn_m, [
    _tt("m1", -42.0, "loisirs", "CINEMA", date_op="2026-09-03"),
    _tt("m2", -17.5, "alimentation", "MARCHE", date_op="2026-09-12"),
    _tt("m3", 1500.0, "revenus", "SALAIRE", date_op="2026-09-28"),
], imp_m)
stockage.upsert_regle_apprise(conn_m, "CINEMA", "loisirs")
conn_m.close()
(ancien_m / "data" / "reports").mkdir()
(ancien_m / "data" / "reports" / "rapport_2026-09.html").write_text("bilan", encoding="utf-8")
(ancien_m / "data" / "models").mkdir()
(ancien_m / "data" / "models" / "classifieur_budgetbot.joblib").write_bytes(b"modele")
(ancien_m / "config" / "personnalisation.yaml").write_text(
    "budgets:\n  loisirs: 123\nalertes:\n  seuil_warning: 0.7\n  seuil_alerte: 0.95\n",
    encoding="utf-8")
empreinte_m = _hash_m.sha256((ancien_m / "data" / "budgetbot.db").read_bytes()).hexdigest()

trouvees_m = _maj.candidats(nouveau_m, raccourcis={})
verifier([a.dossier for a in trouvees_m] == [ancien_m.resolve()]
         and trouvees_m[0].operations == 3 and "28/09/2026" in trouvees_m[0].resume(),
         "ancienne version trouvee a cote (zip extrait a cote) ; vide et nouvelle ecartees")
verifier(len(_maj.candidats(nouveau_m, raccourcis={"Desktop": ancien_m,
                                                   "Startup": nouveau_m})) == 1,
         "raccourcis du Bureau et du Demarrage : meme dossier compte une fois")
verifier(_maj.vient_de(r'"C:\T\BudgetBot\python\pythonw.exe" -s -m budgetbot service',
                       r"C:\T\BudgetBot", posix=False)
         and not _maj.vient_de(r'"C:\T\BudgetBot-2026-10-06\BudgetBot\python\pythonw.exe"',
                               r"C:\T\BudgetBot", posix=False),
         "arret : seul un BudgetBot lance depuis l'ancien dossier (pas un dossier voisin)")

bilan_m = _maj.recuperer(ancien_m, nouveau_m, arreter_instances=False)
cfg_m = configuration.charger(nouveau_m / "config" / "config.yaml",
                              nouveau_m / "config" / "rules.yaml")
conn_m = stockage.connexion(nouveau_m / "data" / "budgetbot.db")
verifier(bilan_m.operations == 3 and bilan_m.regles == 1 and bilan_m.reglages
         and bilan_m.acces_mobile and not bilan_m.avertissements
         and conn_m.execute("SELECT COUNT(*) n FROM transactions").fetchone()["n"] == 3
         and [r["motif"] for r in stockage.regles_apprises(conn_m)] == ["CINEMA"],
         "reprise : operations et regles apprises dans la nouvelle base")
conn_m.close()
verifier(cfg_m.budget_mensuel("loisirs", "2026-09") == 123.0 and cfg_m.seuil_warning == 0.7,
         "reprise : budgets et seuils (personnalisation.yaml)")
verifier(cfg_m.acces_distant.get("actif") is True
         and cfg_m.acces_distant.get("utilisateurs_autorises") == ["ami@example.com"]
         and int(cfg_m.web["port"]) == 8899 and int(cfg_m.acces_distant["port"]) == 8897,
         "reprise : acces depuis le telephone et ports (config.yaml), meme adresse")
verifier((nouveau_m / "data" / "reports" / "rapport_2026-09.html").is_file()
         and (nouveau_m / "data" / "models" / "classifieur_budgetbot.joblib").is_file(),
         "reprise : bilans et modele du dossier data")
verifier(_hash_m.sha256((ancien_m / "data" / "budgetbot.db").read_bytes()).hexdigest()
         == empreinte_m and (ancien_m / "config" / "personnalisation.yaml").is_file(),
         "ancien dossier : base et reglages intacts")
try:
    _maj.recuperer(ancien_m, nouveau_m, arreter_instances=False)
    verifier(False, "une base deja remplie aurait du etre protegee")
except _maj.ErreurMiseAJour:
    verifier(True, "nouvelle version deja utilisee : rien n'est ecrase")
verifier(all(a.dossier != vide_m.resolve()
             for a in _maj.candidats(racine_m / "autre" / "BudgetBot", raccourcis={})),
         "ancienne installation sans operation : jamais proposee")

# Reglages illisibles dans l'ancienne version : donnees reprises, reglages par defaut
nouveau2_m = _installation_m(tmp / "maj2" / "neuf" / "BudgetBot")
(ancien_m / "config" / "personnalisation.yaml").write_text("budgets: [1, 2]\n",
                                                           encoding="utf-8")
bilan2_m = _maj.recuperer(ancien_m, nouveau2_m, arreter_instances=False)
verifier(bilan2_m.operations == 3 and not bilan2_m.reglages and bilan2_m.acces_mobile
         and len(bilan2_m.avertissements) == 1
         and (nouveau2_m / "config" / "personnalisation.yaml.ancienne").is_file()
         and configuration.charger(nouveau2_m / "config" / "config.yaml",
                                   nouveau2_m / "config" / "rules.yaml") is not None,
         "reglages illisibles : operations et acces repris, BudgetBot demarre avec les "
         "reglages par defaut, et le dit")
verifier(_profils_m.adapter_config((configuration.DOSSIER_CONFIG / "config.yaml").read_text(
             encoding="utf-8"), 8899, 8897, [], actif=True).count("actif: true") >= 1,
         "acces ouvert a tout le tailnet (liste vide) : repris tel quel")

# Questions de l'installateur (Entree = oui ; pas de console = ne rien toucher)
import builtins as _builtins_m
import contextlib as _ctx_m
import io as _io_m
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "outils"))
import installer as _installeur_m
neuf_m = _installation_m(racine_m / "BudgetBot-2026-11-01" / "BudgetBot")
_racine_installeur_m, _input_m = _installeur_m.RACINE, _builtins_m.input


def _repondre_m(reponse_m):
    def lire(question):
        if reponse_m is EOFError:
            raise EOFError
        return reponse_m
    return lire


try:
    _installeur_m.RACINE = neuf_m
    choix_m = {}
    for reponse_m in ("", "n", EOFError):
        _builtins_m.input = _repondre_m(reponse_m)
        with _ctx_m.redirect_stdout(_io_m.StringIO()):
            choix_m[reponse_m] = _installeur_m.choisir_ancienne(None, {})
    with _ctx_m.redirect_stdout(_io_m.StringIO()):
        choix_m["non"] = _installeur_m.choisir_ancienne("non", {})
finally:
    _installeur_m.RACINE, _builtins_m.input = _racine_installeur_m, _input_m
ancienne_m = choix_m[""]
verifier(ancienne_m is not None and ancienne_m.dossier in (ancien_m.resolve(),
                                                           nouveau_m.resolve()),
         "installateur : ancienne version proposee, Entree = la reprendre")
verifier(choix_m["n"] is None and choix_m[EOFError] is None and choix_m["non"] is None,
         "installateur : « n », pas de console ou --ancienne-version non : rien n'est repris")

print()
print("=== 35. Windows, macOS, Linux ; sauvegarde pour changer d'ordinateur ===")
import plistlib as _plist_x
import tarfile as _tar_x
import zipfile as _zip_x
from pathlib import PurePosixPath as _Posix_x
from budgetbot import sauvegarde as _sauv, systeme as _sys_x

# Processus : port -> PID -> ligne de commande, sur le systeme courant.
import socket as _socket_x
_prise_x = _socket_x.socket()
_prise_x.bind(("127.0.0.1", 0))
_prise_x.listen(1)
_port_x = _prise_x.getsockname()[1]
try:
    _pid_x = arriere_plan.pid_ecoutant(_port_x)
    verifier(_pid_x == os.getpid(),
             f"{_sys_x.NOM} : PID du processus qui ecoute sur un port ({_pid_x})")
    verifier("recette" in arriere_plan.ligne_de_commande(os.getpid()),
             f"{_sys_x.NOM} : ligne de commande d'un processus")
finally:
    _prise_x.close()
verifier(arriere_plan.pid_ecoutant(_port_x) is None, "port libere : plus de PID")
verifier(_maj.vient_de("/home/a/BudgetBot/.venv/bin/python3 -s -m budgetbot service",
                       _Posix_x("/home/a/BudgetBot"), posix=True)
         and not _maj.vient_de("/home/a/BudgetBot-2/.venv/bin/python3 -s -m budgetbot service",
                               _Posix_x("/home/a/BudgetBot"), posix=True),
         "macOS/Linux : seul un BudgetBot lance depuis CE dossier est arrete")
verifier(arriere_plan._applescript('dit "oui" \\ fin') == '"dit \\"oui\\" \\\\ fin"',
         "macOS : message protege pour AppleScript")

# Raccourcis macOS et Linux : fichiers produits, verifies ici sur tout systeme.
_rac_x = _ilu.module_from_spec(_ilu.spec_from_file_location(
    "creer_raccourcis_x", configuration.RACINE / "outils" / "creer_raccourcis.py"))
_rac_x.__spec__.loader.exec_module(_rac_x)
_racine_x = tmp / "Mon dossier" / "BudgetBot"
_rac_x.RACINE, _rac_x.PYTHON = _racine_x, _racine_x / ".venv" / "bin" / "python3"
icns_x = _rac_x.creer_icone(tmp / "rac_x" / "budgetbot.icns")
verifier(icns_x.read_bytes()[:4] == b"icns", "macOS : icone .icns")
app_x = _rac_x.creer_app_mac(tmp / "rac_x" / "BudgetBot.app", "BudgetBot", ["ouvrir"],
                             icns_x, "local.budgetbot.ouvrir")
script_x = (app_x / "Contents" / "MacOS" / "budgetbot").read_text(encoding="utf-8")
with open(app_x / "Contents" / "Info.plist", "rb") as _f:
    info_x = _plist_x.load(_f)
verifier(info_x["CFBundleExecutable"] == "budgetbot" and info_x["LSUIElement"] is True
         and f"# racine: {_racine_x}" in script_x
         and "cd '" + str(_racine_x) + "'" in script_x
         and "BUDGETBOT_SANS_CONSOLE=1" in script_x and script_x.rstrip().endswith("ouvrir"),
         "macOS : application .app (dossier avec espace protege, sans Terminal)")
agent_x = _rac_x.agent_mac(tmp / "rac_x" / "local.budgetbot.service.plist",
                           "local.budgetbot.service", [])
with open(agent_x, "rb") as _f:
    plist_x = _plist_x.load(_f)
verifier(plist_x["ProgramArguments"][-1] == "service" and plist_x["RunAtLoad"] is True
         and plist_x["WorkingDirectory"] == str(_racine_x),
         "macOS : LaunchAgent du demarrage automatique")
verifier(_rac_x._argument_desktop("/a b/py%") == '"/a b/py%%"'
         and _rac_x._argument_desktop('x"y') == '"x\\\\"y"'
         and _rac_x._argument_desktop("ouvrir") == "ouvrir",
         "Linux : argument Exec protege selon la norme Desktop Entry")
png_x = _rac_x.creer_icone(tmp / "rac_x" / "budgetbot.png")
desktop_x = _rac_x.entree_desktop(tmp / "rac_x" / "budgetbot.desktop", "BudgetBot",
                                  "Ouvrir BudgetBot", ["ouvrir"], png_x, autostart=True)
texte_desktop_x = desktop_x.read_text(encoding="utf-8")
verifier("Exec=env BUDGETBOT_SANS_CONSOLE=1 PYTHONUTF8=1 \"" in texte_desktop_x
         and "\nPath=" in texte_desktop_x
         and "X-GNOME-Autostart-enabled=true" in texte_desktop_x,
         "Linux : entree .desktop (menu, demarrage automatique XDG)")
verifier(_maj._cle_desktop(desktop_x, "Path") == str(_racine_x),
         "mise a jour : dossier relu depuis l'entree du menu Linux")

# Paquets macOS et Linux : scripts executables, fins de ligne Unix, versions.
if (configuration.RACINE / "outils" / "installer.sh").exists():
    for cible_x in ("macos", "linux"):
        arbre_x = tmp / f"paquet_{cible_x}"
        _paquet.copier_code(arbre_x, cible_x)
        scripts_x = [n for n in _paquet.LANCEURS_POSIX[cible_x]] + ["outils/installer.sh",
                                                                    "outils/lancer.sh"]
        verifier(all(b"\r" not in (arbre_x / n).read_bytes() for n in scripts_x)
                 and not any(arbre_x.glob("*.bat"))
                 and "pandas==" in (arbre_x / "requirements-verrouille.txt").read_text(
                     encoding="utf-8"),
                 f"paquet {cible_x} : scripts en fins de ligne Unix, versions verrouillees")
        if cible_x == "macos":
            _paquet.zipper(arbre_x, tmp / "x.zip", unix=True)
            with _zip_x.ZipFile(tmp / "x.zip") as _z:
                droits_x = {i.filename.split("/", 1)[1]: (i.external_attr >> 16) & 0o777
                            for i in _z.infolist()}
            verifier(droits_x["Installer BudgetBot.command"] == 0o755
                     and droits_x["budgetbot/web.py"] == 0o644,
                     "zip macOS : .command executables, le reste en lecture")
        else:
            _paquet.tarer(arbre_x, tmp / "x.tar.gz")
            with _tar_x.open(tmp / "x.tar.gz") as _t:
                modes_x = {m.name: m.mode for m in _t.getmembers()}
            verifier(modes_x["BudgetBot/installer.sh"] == 0o755
                     and modes_x["BudgetBot/budgetbot/web.py"] == 0o644,
                     "archive Linux : scripts executables, le reste en lecture")

# Sauvegarde : faite ici, restauree « sur un autre ordinateur »
db_s = tmp / "sauvegarde_source.db"
conn_s = stockage.connexion(db_s)
imp_s = stockage.enregistrer_import(conn_s, "s.csv", "s", 0, None, None)
stockage.inserer_transactions(conn_s, [
    _tt("s1", -12.0, "loisirs", "CINEMA", date_op="2026-09-02"),
    _tt("s2", -30.0, "alimentation", "MARCHE", date_op="2026-10-01")], imp_s)
stockage.upsert_regle_apprise(conn_s, "CINEMA", "loisirs")
conn_s.close()
dossier_s = _installation_m(tmp / "ordi_a" / "BudgetBot")
(dossier_s / "config" / "personnalisation.yaml").write_text("budgets:\n  loisirs: 77\n",
                                                             encoding="utf-8")
cfg_s = configuration.charger(dossier_s / "config" / "config.yaml",
                              dossier_s / "config" / "rules.yaml")
app_s = web.creer_app(cfg_s, db_s).test_client()
r_s = app_s.post("/sauvegarde")
verifier(r_s.status_code == 200 and r_s.mimetype == "application/zip"
         and "budgetbot-sauvegarde-" in r_s.headers.get("Content-Disposition", "")
         and r_s.headers.get("Cache-Control") == "no-store",
         "Reglages : « Telecharger une sauvegarde » (zip, jamais en cache)")
zip_s = tmp / "sauvegarde.zip"
zip_s.write_bytes(r_s.data)
verifier(_sauv.lire(zip_s).operations == 2, "sauvegarde lisible : 2 operations")
verifier(app_s.post("/sauvegarde", headers={"Sec-Fetch-Site": "cross-site"}).status_code
         == 403, "sauvegarde demandee depuis un autre site : refusee")

dossier_b = _installation_m(tmp / "ordi_b" / "BudgetBot")
cfg_b = configuration.charger(dossier_b / "config" / "config.yaml",
                              dossier_b / "config" / "rules.yaml")
db_b = tmp / "ordi_b.db"
stockage.connexion(db_b).close()
app_b = web.creer_app(cfg_b, db_b).test_client()
verifier("Restaure ta sauvegarde" in app_b.get("/importer").get_data(as_text=True),
         "nouvel ordinateur : l'onglet Importer propose de restaurer")
import io as _io_s
r_b = app_b.post("/restauration", data={"fichier": (_io_s.BytesIO(zip_s.read_bytes()),
                                                    "sauvegarde.zip")},
                 content_type="multipart/form-data")
conn_b = stockage.connexion(db_b)
verifier(r_b.status_code == 302 and "restaur" in r_b.headers["Location"].lower()
         and conn_b.execute("SELECT COUNT(*) n FROM transactions").fetchone()["n"] == 2
         and [r["motif"] for r in stockage.regles_apprises(conn_b)] == ["CINEMA"]
         and cfg_b.budget_mensuel("loisirs", "2026-10") == 77.0,
         "restauration : operations, regles et budgets sur le nouvel ordinateur")
conn_b.close()
r_b2 = app_b.post("/restauration", data={"fichier": (_io_s.BytesIO(zip_s.read_bytes()),
                                                     "sauvegarde.zip")},
                  content_type="multipart/form-data")
verifier("remplacer" in r_b2.headers["Location"].lower(),
         "restauration sur des operations existantes : demande de confirmer")
r_b3 = app_b.post("/restauration", data={"fichier": (_io_s.BytesIO(b"pas un zip"), "x.zip"),
                                         "remplacer": "on"},
                  content_type="multipart/form-data")
verifier("sauvegarde%20de%20BudgetBot" in r_b3.headers["Location"]
         or "sauvegarde+de+BudgetBot" in r_b3.headers["Location"],
         "fichier quelconque : refuse avec un message clair")
_zip_piege = tmp / "piege.zip"
with _zip_x.ZipFile(zip_s) as _source, _zip_x.ZipFile(_zip_piege, "w") as _piege:
    for _info in _source.infolist():
        _piege.writestr(_info, _source.read(_info.filename))
    _piege.writestr("releves/../../evasion.txt", "x")
conn_b = stockage.connexion(db_b)
_sauv.restaurer(_zip_piege, conn_b, cfg_b, remplacer=True)
conn_b.close()
verifier(not (tmp / "evasion.txt").exists() and not (db_b.parent / "evasion.txt").exists(),
         "sauvegarde piegee : aucun fichier ecrit hors du dossier des releves")
verifier(any(p.name.startswith("avant-restauration-")
             for p in _sauv.dossier_sauvegardes(db_b).iterdir()),
         "remplacement : l'etat d'avant est garde dans une sauvegarde automatique")
# Installateur : fichier glisse dans la fenetre
verifier(_installeur_m._chemin_glisse('"C:\\Users\\a b\\x.zip"') == Path("C:\\Users\\a b\\x.zip")
         and _installeur_m._chemin_glisse("   ") is None,
         "installateur : fichier glisse dans la fenetre (guillemets retires)")

# Mac : le double-clic est refuse sur un fichier recu par Internet
if (configuration.RACINE / "outils" / "installer.sh").exists():
    texte_mac_x = (tmp / "paquet_macos" / _paquet.LISEZ_MOI_MAC).read_text(encoding="utf-8-sig")
    verifier("endommagé" in texte_mac_x and "bash" in texte_mac_x and "Annuler" in texte_mac_x,
             "paquet macOS : marche a suivre si le Mac bloque, lisible sans rien lancer")
    verifier(not (tmp / "paquet_linux" / _paquet.LISEZ_MOI_MAC).exists(),
             "paquet Linux : pas de consigne propre au Mac")
    verifier("chmod +x" in (configuration.RACINE / "outils" / "installer.sh").read_text(
                 encoding="utf-8"),
             "installation : lanceurs de nouveau executables pour les double-clics suivants")
if (configuration.RACINE / "docs" / "INSTALLATION.md").exists():
    notice_x = (configuration.RACINE / "docs" / "INSTALLATION.md").read_text(encoding="utf-8")
    verifier("est endommagé" in notice_x and "Ouvrir quand même" not in notice_x,
             "mode d'emploi : message exact du Mac, pas de bouton qui n'existe pas toujours")

# Dossier synchronise : les operations partiraient en ligne
for chemin_x, service_x in ((r"C:\Users\a\OneDrive\Documents\BudgetBot", "OneDrive"),
                            ("/Users/a/Library/Mobile Documents/com~apple~CloudDocs/BudgetBot",
                             "iCloud"),
                            ("/Users/a/Dropbox/BudgetBot", "Dropbox"),
                            ("/Users/a/Library/CloudStorage/GoogleDrive-a/BudgetBot",
                             "Google Drive"),
                            ("/home/a/BudgetBot", None),
                            (r"C:\Users\a\BudgetBot", None)):
    verifier(_sys_x.service_en_ligne(chemin_x) == service_x,
             f"dossier {chemin_x} -> {service_x}")
_racine_i, _input_i = _installeur_m.RACINE, _builtins_m.input
try:
    _sortie_i = _io_m.StringIO()
    with _ctx_m.redirect_stdout(_sortie_i):
        _installeur_m.RACINE = Path("/x/OneDrive/BudgetBot")
        _builtins_m.input = _repondre_m("")
        refus_i = _installeur_m.dossier_acceptable()
        _builtins_m.input = _repondre_m(EOFError)
        refus2_i = _installeur_m.dossier_acceptable()
        _builtins_m.input = _repondre_m("o")
        accord_i = _installeur_m.dossier_acceptable()
        _installeur_m.RACINE = tmp / "BudgetBot"
        local_i = _installeur_m.dossier_acceptable()
finally:
    _installeur_m.RACINE, _builtins_m.input = _racine_i, _input_i
verifier(not refus_i and not refus2_i and accord_i and local_i,
         "installation dans OneDrive : refusee sauf accord explicite ; dossier local : rien a dire")

print()
print("=== 36. Compter ou non une operation, la supprimer ===")
import sqlite3 as _sqlite_c

# Base d'une version precedente (sans la colonne) : mise a niveau, tout compte.
db_ancienne_c = tmp / "ancienne_sans_exclue.db"
_brut_c = _sqlite_c.connect(db_ancienne_c)
_brut_c.executescript(stockage.SCHEMA.replace(
    "    exclue       INTEGER NOT NULL DEFAULT 0,      -- 0 comptee, 1 non comptee, 2 supprimee\n",
    ""))
_brut_c.execute("INSERT INTO transactions (uid, date_op, mois, libelle, signature, montant, "
                "compte, cree_le, maj_le) VALUES ('v1', '2026-03-02', '2026-03', 'X', 'X', "
                "-10, 'A', 'x', 'x')")
_brut_c.commit()
verifier("exclue" not in {r[1] for r in _brut_c.execute("PRAGMA table_info(transactions)")},
         "jeu d'essai : base sans la colonne exclue")
_brut_c.close()
conn_c = stockage.connexion(db_ancienne_c)
verifier(conn_c.execute("SELECT COUNT(*) n FROM comptees").fetchone()["n"] == 1
         and conn_c.execute("SELECT exclue FROM transactions").fetchone()["exclue"] == 0,
         "base d'une version precedente : colonne ajoutee, operations toujours comptees")
conn_c.close()

db_c = tmp / "comptage.db"
conn_c = stockage.connexion(db_c)
imp_c = stockage.enregistrer_import(conn_c, "c.csv", "c", 0, None, None)
stockage.inserer_transactions(conn_c, [
    _tt("c_loyer", -800.0, "logement", "LOYER", date_op="2026-03-05"),
    _tt("c_course", -50.0, "alimentation", "MARCHE", date_op="2026-03-07"),
    _tt("c_salaire", 2000.0, "revenus", "SALAIRE", date_op="2026-03-01"),
    _tt("c_prime", 300.0, "revenus", "PRIME EXCEPTIONNELLE", date_op="2026-03-20"),
    _tt("c_ordi", -1200.0, "divers", "ORDINATEUR REMBOURSE PAR L EMPLOYEUR",
        date_op="2026-03-12"),
    _tt("c_doublon", -50.0, "alimentation", "MARCHE BIS", date_op="2026-03-08"),
], imp_c)
avant_c = mod_budget.analyser_mois(conn_c, cfg_g, "2026-03")
stockage.changer_comptage(conn_c, ["c_ordi", "c_prime"], stockage.NON_COMPTEE)
apres_c = mod_budget.analyser_mois(conn_c, cfg_g, "2026-03")
verifier(round(avant_c.total_depenses - apres_c.total_depenses, 2) == 1200.0
         and round(avant_c.total_revenus - apres_c.total_revenus, 2) == 300.0
         and round(apres_c.flux_reel - avant_c.flux_reel, 2) == 900.0,
         "non comptee : sortie ET entree retirees des depenses, revenus et du flux reel")
verifier(apres_c.nb_non_comptees == 2 and apres_c.net_non_comptees == -900.0
         and apres_c.nb_transactions == avant_c.nb_transactions - 2,
         "non comptees : comptees a part (2, -900,00), plus dans le nombre d'operations")
verifier([l.realise for l in apres_c.lignes if l.categorie == "divers"][0] == 0.0,
         "non comptee : hors de la ligne de budget de sa categorie")
verifier(all(r["libelle"] != "ORDINATEUR REMBOURSE PAR L EMPLOYEUR"
             for r in mod_budget.plus_grosses_depenses(conn_c, ["2026-03"], 8)),
         "non comptee : hors des plus grosses depenses")
evo_c = mod_budget.evolution_mensuelle(conn_c, cfg_g, mod_budget.construire_periode(conn_c, "2026"))
verifier(not any(s["cle"] == "divers" for s in evo_c["series"]),
         "non comptee : hors du graphique d'evolution")
annee_c = mod_budget.analyser_periode(conn_c, cfg_g,
                                      mod_budget.construire_periode(conn_c, "2026"))
verifier(annee_c.total_depenses == apres_c.total_depenses and annee_c.nb_non_comptees == 2,
         "non comptee : hors des totaux d'une annee aussi")
html_c = mod_rapport.generer(conn_c, cfg_g, "2026-03", ("html",))["html"].read_text(
    encoding="utf-8")
verifier("2 opération(s) non comptée(s)" in html_c, "bilan : les non comptees y sont signalees")

stockage.changer_comptage(conn_c, ["c_doublon"], stockage.SUPPRIMEE)
supprime_c = mod_budget.analyser_mois(conn_c, cfg_g, "2026-03")
verifier(round(apres_c.total_depenses - supprime_c.total_depenses, 2) == 50.0
         and all(t["uid"] != "c_doublon" for t in stockage.transactions(conn_c, mois="2026-03")),
         "supprimee : hors des chiffres et des listes")
nouvelles_c, _ = stockage.inserer_transactions(conn_c, [
    _tt("c_doublon", -50.0, "alimentation", "MARCHE BIS", date_op="2026-03-08")], imp_c)
verifier(nouvelles_c == 0 and "c_doublon" in stockage.uids_existants(conn_c, ["c_doublon"]),
         "supprimee : ne revient pas en reimportant le meme releve")
stockage.changer_comptage(conn_c, ["c_doublon"], stockage.COMPTEE)
verifier(mod_budget.analyser_mois(conn_c, cfg_g, "2026-03").total_depenses
         == apres_c.total_depenses, "restauree : compte de nouveau")
stockage.changer_comptage(conn_c, ["c_doublon"], stockage.SUPPRIMEE)
conn_c.close()

# Interface : detail d'une categorie, accueil, reglages
app_c = web.creer_app(cfg_g, db_c).test_client()
page_c = app_c.get("/categorie/alimentation?periode=2026-03").get_data(as_text=True)
verifier("name='compter__c_course' checked" in page_c and "Supprimer</button>" in page_c
         and "1 opération(s) supprimée(s)" in page_c and "MARCHE BIS" in page_c,
         "detail : case Compter cochee, bouton Supprimer, supprimee restaurable en bas")
champs_c = {"uid": ["c_course"], "cat__c_course": "alimentation", "comptage": "1"}
r_c = app_c.post("/categorie/alimentation?periode=2026-03", data=champs_c)
conn_c = stockage.connexion(db_c)
verifier(r_c.status_code == 302
         and stockage.transaction(conn_c, "c_course")["exclue"] == stockage.NON_COMPTEE,
         "detail : case decochee -> operation non comptee, enregistree")
conn_c.close()
page_c = app_c.get("/categorie/alimentation?periode=2026-03").get_data(as_text=True)
verifier("class=non-comptee" in page_c and "non comptée</span>" in page_c
         and "Non comptées" in page_c and "Opérations comptées" in page_c,
         "detail : ligne grisee, tuile « Non comptees »")
accueil_c = app_c.get("/?periode=2026-03").get_data(as_text=True)
verifier("opération(s) non comptée(s) sur la période" in accueil_c
         and "/categorie/alimentation" in accueil_c,
         "accueil : non comptees signalees, avec lien vers leur categorie")
app_c.post("/categorie/alimentation?periode=2026-03",
           data={"uid": ["c_course"], "cat__c_course": "alimentation"})
conn_c = stockage.connexion(db_c)
verifier(stockage.transaction(conn_c, "c_course")["exclue"] == stockage.NON_COMPTEE,
         "formulaire sans les cases (page plus ancienne) : rien n'est change")
conn_c.close()
r_c = app_c.post("/categorie/alimentation?periode=2026-03",
                 data={"uid": ["c_course"], "cat__c_course": "alimentation",
                       "comptage": "1", "compter__c_course": "on"})
r_c = app_c.post("/operation/supprimer", data={
    "operation": "c_loyer", "retour": "/categorie/logement?periode=2026-03"})
conn_c = stockage.connexion(db_c)
verifier(r_c.status_code == 302 and r_c.headers["Location"].startswith(
             "/categorie/logement?periode=2026-03&message=")
         and stockage.transaction(conn_c, "c_course")["exclue"] == stockage.COMPTEE
         and stockage.transaction(conn_c, "c_loyer")["exclue"] == stockage.SUPPRIMEE,
         "case recochee : comptee ; « Supprimer » : supprimee, retour sur la page")
conn_c.close()
r_c = app_c.post("/operation/restaurer", data={"operation": "c_loyer",
                                               "retour": "//site-externe.example/x"})
conn_c = stockage.connexion(db_c)
verifier(r_c.headers["Location"].startswith("/?message=")
         and stockage.transaction(conn_c, "c_loyer")["exclue"] == stockage.COMPTEE,
         "« Restaurer » : comptee ; retour vers un autre site refuse")
conn_c.close()
verifier(app_c.post("/operation/supprimer", data={"operation": "c_loyer"},
                    headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403,
         "suppression demandee depuis un autre site : refusee")
reglages_c = app_c.get("/reglages").get_data(as_text=True)
verifier("Ce que fait le <strong>type</strong>" in reglages_c
         and "<strong>Virement interne</strong>" in reglages_c
         and "<strong>Transfert</strong>" not in reglages_c,
         "Reglages : chaque type explique, avec les noms de la liste des types")

# Sauvegarde : les etats suivent sur l'autre ordinateur
conn_c = stockage.connexion(db_c)
_sauv.creer(conn_c, cfg_g, tmp / "comptage.zip")
conn_c.close()
conn_c2 = stockage.connexion(tmp / "comptage_restauree.db")
_sauv.restaurer(tmp / "comptage.zip", conn_c2, cfg_g)
verifier(stockage.transaction(conn_c2, "c_ordi")["exclue"] == stockage.NON_COMPTEE
         and stockage.transaction(conn_c2, "c_doublon")["exclue"] == stockage.SUPPRIMEE,
         "sauvegarde restauree : non comptees et supprimees le restent")
conn_c2.close()


# Non classe : compte en attendant d'etre classe, chaque sens a sa place
db_nc = tmp / "non_classe.db"
conn_nc = stockage.connexion(db_nc)
imp_nc = stockage.enregistrer_import(conn_nc, "nc.csv", "nc", 0, None, None)
stockage.inserer_transactions(conn_nc, [
    _tt("nc_salaire", 2000.0, "a_classer", "VIR EMPLOYEUR INCONNU", date_op="2026-04-01"),
    _tt("nc_achat", -350.0, "a_classer", "CB BOUTIQUE INCONNUE", date_op="2026-04-03"),
    _tt("nc_course", -60.0, "alimentation", "MARCHE", date_op="2026-04-04"),
    _tt("nc_virement", -500.0, "virement_interne", "VIR VERS LIVRET A", date_op="2026-04-05"),
], imp_nc)
s_nc = mod_budget.analyser_mois(conn_nc, cfg_g, "2026-04")
verifier(s_nc.total_depenses == 410.0 and s_nc.total_revenus == 2000.0,
         "non classe : sortie dans les depenses, entree dans les revenus (pas une "
         "« depense negative »)")
verifier(abs(s_nc.flux_reel - (s_nc.solde + s_nc.net_virements_internes)) < 0.01
         and s_nc.net_virements_internes == -500.0,
         "virements internes : seul ecart restant avec l'argent reellement sorti")
verifier([r["libelle"] for r in mod_budget.plus_grosses_depenses(
             conn_nc, ["2026-04"], 8, exclure=tuple(cfg_g.categories_hors_totaux()))]
         == ["CB BOUTIQUE INCONNUE", "MARCHE"],
         "plus grosses depenses : le non classe y figure, les virements internes non")
conn_nc.close()
accueil_nc = web.creer_app(cfg_g, db_nc).test_client().get("/?periode=2026-04").get_data(
    as_text=True)
verifier("opération(s) à classer</a>" in accueil_nc and "déjà comptée(s)" in accueil_nc
         and "non classé −" not in accueil_nc and "non classé -" not in accueil_nc,
         "accueil : le non classe est dit compte, plus presente comme un ecart")

print()
print("=== 37. Validation : compter ou supprimer ; un seul mot, « operation » ===")
db_v = tmp / "validation_compter.db"
conn_v = stockage.connexion(db_v)
imp_v = stockage.enregistrer_import(conn_v, "v.csv", "v", 0, None, None)
stockage.inserer_transactions(conn_v, [
    _tt("v_a", -20.0, "alimentation", "MARCHE", statut="a_valider", date_op="2026-05-02"),
    _tt("v_b", -20.0, "alimentation", "MARCHE DOUBLON", statut="a_valider",
        date_op="2026-05-02"),
    _tt("v_c", -99.0, "loisirs", "CINEMA", statut="a_valider", date_op="2026-05-03"),
], imp_v)
conn_v.close()
cv = web.creer_app(cfg_g, db_v).test_client()
page_v = cv.get("/valider").get_data(as_text=True)
verifier(page_v.count("name='compter__v_") == 3 and page_v.count(">Supprimer</button>") == 3
         and page_v.index("<button type='submit' hidden") < page_v.index(">Supprimer</button>"),
         "validation : case Compter et Supprimer par ligne ; la touche Entree valide, ne "
         "supprime pas")
r_v = cv.post("/valider", data={
    "comptage": "1", "ligne": ["v_a", "v_b", "v_c"],
    "compter__v_a": "on", "compter__v_c": "on",
    "valider": ["v_a", "v_b"], "cat__v_a": "alimentation", "cat__v_b": "alimentation"})
conn_v = stockage.connexion(db_v)
verifier(r_v.status_code == 302
         and stockage.transaction(conn_v, "v_b")["exclue"] == stockage.NON_COMPTEE
         and stockage.transaction(conn_v, "v_a")["statut"] == "valide"
         and stockage.transaction(conn_v, "v_c")["statut"] == "a_valider"
         and stockage.transaction(conn_v, "v_c")["exclue"] == stockage.COMPTEE,
         "validation : decocher Compter exclut, independamment de la case de validation")
conn_v.close()
r_v = cv.post("/operation/supprimer", data={"operation": "v_c", "retour": "/valider"})
verifier(r_v.headers["Location"].startswith("/valider?message=")
         and "CINEMA" not in cv.get("/valider").get_data(as_text=True),
         "validation : « Supprimer » retire la ligne et revient sur la page de validation")

# Vocabulaire : « operation » partout dans ce que la personne lit
pages_v = "".join(cv.get(u).get_data(as_text=True)
                  for u in ("/", "/valider", "/reglages", "/importer", "/regles",
                            "/categorie/alimentation"))
verifier("ransaction" not in pages_v,
         "interface : jamais « transaction », toujours « operation »")
conn_v = stockage.connexion(db_v)
md_v = mod_rapport.generer(conn_v, cfg_g, "2026-05", ("md", "html"))
conn_v.close()
verifier(not any("ransaction" in f.read_text(encoding="utf-8") for f in md_v.values()
                if f.suffix in (".md", ".html")),
         "bilans : jamais « transaction »")


print("=== 38. Epargne : hors de l'excedent, seul le gain compte ===")
dossier_e = tmp / "config_epargne"
dossier_e.mkdir()
_shutil.copy(configuration.DOSSIER_CONFIG / "rules.yaml", dossier_e / "rules.yaml")
_shutil.copy(configuration.DOSSIER_CONFIG / "config.yaml", dossier_e / "config.yaml")
cfg_e = configuration.charger(dossier_e / "config.yaml", dossier_e / "rules.yaml")
fm = lambda v: mod_budget.formater_montant(v, "EUR")

# Le cas de septembre : 3 500 places ne font pas un deficit de 3 304
db_e1 = tmp / "epargne_1.db"
conn_e = stockage.connexion(db_e1)
imp_e = stockage.enregistrer_import(conn_e, "e.csv", "e", 0, None, None)
stockage.inserer_transactions(conn_e, [
    _tt("e_sal", 2000.0, "revenus", "SALAIRE", date_op="2026-09-01"),
    _tt("e_cour", -1804.0, "alimentation", "COURSES", date_op="2026-09-05"),
    _tt("e_vers", -3500.0, "epargne", "VERS LIVRET", date_op="2026-09-10"),
    _tt("e_retr", 4000.0, "epargne", "RETRAIT LIVRET", date_op="2026-10-03"),
], imp_e)
s_sep = mod_budget.analyser_mois(conn_e, cfg_e, "2026-09")
verifier(round(s_sep.solde, 2) == 196.0 and s_sep.apport_epargne == -3500.0,
         f"septembre : excedent +196, pas -3304 ; 3500 places a part "
         f"({s_sep.solde}, {s_sep.apport_epargne})")
verifier(s_sep.total_epargne == 3500.0 and s_sep.gains_epargne == 0.0,
         "versement : compte pour l'objectif d'epargne, aucun gain")
verifier(abs(s_sep.flux_reel - (s_sep.solde + s_sep.apport_epargne
                                + s_sep.net_virements_internes)) < 0.01,
         "septembre : argent sorti = excedent + epargne placee")
s_oct = mod_budget.analyser_mois(conn_e, cfg_e, "2026-10")
verifier(s_oct.gains_epargne == 500.0 and round(s_oct.solde, 2) == 500.0
         and s_oct.apport_epargne == 3500.0 and s_oct.total_revenus == 500.0,
         f"retrait de 4000 sur 3500 places : 500 de gain, pas 4000 de benefice "
         f"({s_oct.solde}, {s_oct.apport_epargne})")
verifier(abs(s_oct.flux_reel - (s_oct.solde + s_oct.apport_epargne)) < 0.01,
         "octobre : argent entre = gain + capital repris")
s_tout_e = mod_budget.analyser_periode(conn_e, cfg_e,
                                       mod_budget.construire_periode(conn_e, "tout"))
verifier(round(s_tout_e.solde, 2) == 696.0 and s_tout_e.gains_epargne == 500.0,
         "sur toute la periode : 196 + 500 de gain")
cmp_e = mod_budget.comparer_periodes(conn_e, cfg_e, "2026-09", "2026-10")
verifier(cmp_e["a"]["totaux"]["excedent"] == 196.0 and cmp_e["a"]["totaux"]["epargne"] == -3500.0
         and cmp_e["b"]["totaux"]["revenus"] == 500.0,
         "comparer : meme regle (excedent sans l'epargne, gain en revenus)")
conn_e.close()

app_e = web.creer_app(cfg_e, db_e1)
app_e.config["TESTING"] = True
ce = app_e.test_client()
acc_sep = ce.get("/?periode=2026-09").get_data(as_text=True)
verifier("Excédent" in acc_sep and "+" + fm(196) in acc_sep and "placée, hors excédent" in acc_sep
         and "épargne placée " + fm(-3500) in acc_sep,
         "accueil septembre : excedent +196, epargne placee hors excedent et dans l'ecart")
acc_oct = ce.get("/?periode=2026-10").get_data(as_text=True)
verifier("dont +" + fm(500) + " gagnés sur ton épargne" in acc_oct
         and "capital repris, hors excédent" in acc_oct,
         "accueil octobre : gain dans les revenus, capital repris a part")
page_r = ce.get("/reglages").get_data(as_text=True)
verifier("Épargne déjà placée" in page_r and "name='capital__epargne'" in page_r
         and "de gains comptés en revenus" in page_r,
         "reglages : capital deja place et etat de chaque epargne")

# Capital place avant les releves : le retrait n'est plus un gain
r_e = ce.post("/reglages", data={"action": "capital_epargne", "capital__epargne": "10000"})
verifier(r_e.status_code == 302 and cfg_e.capital_initial("epargne") == 10000.0,
         "reglages : capital initial enregistre")
verifier("capital_initial: 10000" in (dossier_e / "personnalisation.yaml").read_text(
    encoding="utf-8"), "capital initial ecrit dans personnalisation.yaml")
conn_e = stockage.connexion(db_e1)
s_oct2 = mod_budget.analyser_mois(conn_e, cfg_e, "2026-10")
verifier(s_oct2.gains_epargne == 0.0 and round(s_oct2.solde, 2) == 0.0
         and s_oct2.apport_epargne == 4000.0,
         "avec 10000 deja places : retirer 4000 n'est pas un gain")
verifier(mod_budget.suivi_epargne(conn_e, cfg_e).capital["epargne"] == 9500.0,
         "capital restant : 10000 + 3500 - 4000")
conn_e.close()
r_e = ce.post("/reglages", data={"action": "capital_epargne", "capital__epargne": "-5"})
verifier(r_e.status_code == 200 and cfg_e.capital_initial("epargne") == 10000.0,
         "capital negatif refuse, l'ancien reste")
try:
    _reglages_g.modifier_capital_epargne(cfg_e, {"alimentation": "100"})
    verifier(False, "capital sur une categorie qui n'est pas de l'epargne refuse")
except _reglages_g.ErreurReglage:
    verifier(True, "capital sur une categorie qui n'est pas de l'epargne refuse")
_reglages_g.modifier_capital_epargne(cfg_e, {"epargne": ""})
verifier(cfg_e.capital_initial("epargne") == 0.0, "champ vide : capital remis a 0")
(dossier_e / "personnalisation.yaml").write_text(
    "categories:\n  epargne:\n    capital_initial: -3\n", encoding="utf-8")
try:
    configuration.charger(dossier_e / "config.yaml", dossier_e / "rules.yaml")
    verifier(False, "capital_initial negatif a la main : configuration refusee")
except configuration.ErreurConfig:
    verifier(True, "capital_initial negatif a la main : configuration refusee")
(dossier_e / "personnalisation.yaml").unlink()
cfg_e.recharger_si_modifie(forcer=True)

# Retrait partiel, puis le reste ; deux epargnes suivies chacune a part
cle_b = _reglages_g.ajouter_categorie(cfg_e, "Livret B", "epargne", None)
db_e2 = tmp / "epargne_2.db"
conn_e = stockage.connexion(db_e2)
imp_e = stockage.enregistrer_import(conn_e, "e2.csv", "e2", 0, None, None)
stockage.inserer_transactions(conn_e, [
    _tt("p_vers", -3500.0, "epargne", "VERS LIVRET", date_op="2026-09-10"),
    _tt("p_b", -1000.0, cle_b, "VERS LIVRET B", date_op="2026-09-12"),
    _tt("p_r1", 2000.0, "epargne", "RETRAIT LIVRET", date_op="2026-10-03"),
    _tt("p_r2", 1600.0, "epargne", "RETRAIT LIVRET", date_op="2026-11-03"),
    _tt("p_rb", 1200.0, cle_b, "RETRAIT LIVRET B", date_op="2026-12-03"),
], imp_e)
suivi_e = mod_budget.suivi_epargne(conn_e, cfg_e)
verifier(suivi_e.gains_sur(["2026-10"]) == 0.0,
         "retirer 2000 sur 3500 places : rien de gagne, 1500 encore places")
verifier(suivi_e.gains_sur(["2026-11"]) == 100.0 and suivi_e.capital["epargne"] == 0.0,
         "retirer ensuite 1600 : 1500 de capital, 100 de gain")
verifier(suivi_e.gains_sur(["2026-12"], cle_b) == 200.0 and suivi_e.gains_sur(["2026-12"], "epargne") == 0.0,
         "deux epargnes : chacune son capital (le Livret B ne puise pas dans l'autre)")
s_oct3 = mod_budget.analyser_mois(conn_e, cfg_e, "2026-10")
verifier(round(s_oct3.solde, 2) == 0.0 and s_oct3.apport_epargne == 2000.0,
         "retrait partiel : excedent inchange, capital repris a part")
md_e = mod_rapport.generer(conn_e, cfg_e, "2026-11", ("md", "html"))
conn_e.close()
texte_md = md_e["md"].read_text(encoding="utf-8") if "md" in md_e else next(
    f for f in md_e.values() if f.suffix == ".md").read_text(encoding="utf-8")
verifier("(revenus + dépenses)" in texte_md and "dont gains sur ton épargne" in texte_md
         and "Épargne, hors excédent" in texte_md,
         "bilan : excedent sans l'epargne, gain detaille")

print("\n" + "=" * 72)
if echecs:
    print(f"  {len(echecs)} ECHEC(S) :")
    for e in echecs:
        print(f"    - {e}")
else:
    print("  Recette complete : tout passe.")
print("=" * 72)
print(f"\n  (base jetable : {tmp})")
sys.exit(1 if echecs else 0)
