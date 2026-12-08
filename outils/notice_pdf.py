r"""Notice d'utilisation en PDF, vierge ou remplie pour un profil.

    .venv\Scripts\python.exe outils\notice_pdf.py
        -> docs\NOTICE-UTILISATEUR.pdf (tableau a remplir a la main)

    .venv\Scripts\python.exe outils\notice_pdf.py --profil marie --aide "Alex, 06 00 00 00 00"
        -> profils\marie\Notice BudgetBot - Marie.pdf (tableau rempli)

Source unique : docs/NOTICE-UTILISATEUR.md. Le PDF est imprime par Microsoft
Edge (ou Chrome) en mode sans fenetre, a partir d'une page HTML locale qui ne
charge aucune ressource distante. Aucune bibliotheque supplementaire.

Le profil fournit le prenom, l'adresse et l'identite attendue ; Tailscale (en
lecture seule) fournit le nom de la machine et du tailnet. La version remplie
contient donc des informations personnelles : elle est rangee dans le dossier
du profil, que .gitignore exclut, et non dans docs/.
"""

from __future__ import annotations

import argparse
import html
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
SOURCE = RACINE / "docs" / "NOTICE-UTILISATEUR.md"
SORTIE_VIERGE = RACINE / "docs" / "NOTICE-UTILISATEUR.pdf"

NAVIGATEURS = [
    Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
    / "Microsoft" / "Edge" / "Application" / "msedge.exe",
    Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
    / "Microsoft" / "Edge" / "Application" / "msedge.exe",
    Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
    / "Google" / "Chrome" / "Application" / "chrome.exe",
]

TITRE_TABLEAU_VIERGE = "## À remplir par la personne qui héberge BudgetBot"
TITRE_TABLEAU_REMPLI = "## Tes informations de connexion"
CONSIGNE_TABLEAU = (
    "Avant de transmettre cette notice, complète ce tableau. Les valeurs exactes sont\n"
    "affichées par la commande `python -m budgetbot profil --detail`.\n")
INTRO_GENERIQUE = (
    "Cette notice est destinée à la personne qui va **utiliser** BudgetBot, sur son\n"
    "propre profil. Elle peut être imprimée ou envoyée telle quelle.")


# ---------------------------------------------------------------------------
# Remplissage du tableau
# ---------------------------------------------------------------------------
def _cellule(valeur: str) -> str:
    """Valeur sure pour une cellule de tableau Markdown (ni | ni saut de ligne)."""
    return " ".join(str(valeur).replace("|", "/").split())


def remplir(source: str, valeurs: dict[str, str], prenom: str) -> str:
    """Tableau rempli, consigne a l'hote retiree, introduction personnalisee.

    `valeurs` associe le debut de la 1re colonne (« Ton prénom ») a la valeur.
    Une ligne sans valeur garde ses pointilles, a completer a la main.
    """
    texte = source.replace("\r\n", "\n")
    for attendu in (TITRE_TABLEAU_VIERGE, CONSIGNE_TABLEAU, INTRO_GENERIQUE):
        if attendu not in texte:
            raise SystemExit(
                f"La notice a change : passage introuvable, rien n'est rempli.\n"
                f"  {attendu.splitlines()[0]}")
    texte = texte.replace(TITRE_TABLEAU_VIERGE, TITRE_TABLEAU_REMPLI)
    texte = texte.replace(CONSIGNE_TABLEAU + "\n", "")
    texte = texte.replace(
        INTRO_GENERIQUE,
        f"Cette notice t'est destinée, {_cellule(prenom)} : elle explique comment "
        f"utiliser\nton profil BudgetBot, de la première connexion au bilan mensuel.")

    lignes = []
    restants = dict(valeurs)
    for ligne in texte.split("\n"):
        cellules = ligne.strip().strip("|").split("|") if ligne.startswith("| ") else []
        if len(cellules) == 2:
            etiquette = cellules[0].strip()
            for debut, valeur in list(restants.items()):
                if valeur and etiquette.startswith(debut):
                    propre = _cellule(valeur)
                    # Le gras ne traverse pas un `code` : on n'en met pas autour.
                    affiche = propre if propre.startswith("`") else f"**{propre}**"
                    ligne = f"| {etiquette} | {affiche} |"
                    del restants[debut]
                    break
        lignes.append(ligne)
    oublies = [debut for debut, valeur in restants.items() if valeur]
    if oublies:
        raise SystemExit(f"Ligne(s) du tableau introuvable(s) : {', '.join(oublies)}")
    return "\n".join(lignes)


# ---------------------------------------------------------------------------
# Markdown -> HTML (le sous-ensemble utilise par la notice, rien de plus)
# ---------------------------------------------------------------------------
_PUCE = re.compile(r"^(?P<marque>-|\d+\.)\s+(?P<texte>.*)$")
_SEPARATEUR = re.compile(r"^:?-{3,}:?$")


def _en_ligne(texte: str) -> str:
    """Gras, italique, code, liens. Le texte est echappe avant tout balisage."""
    morceaux = re.split(r"(`[^`]+`)", texte)
    sortie = []
    for morceau in morceaux:
        if len(morceau) >= 2 and morceau.startswith("`") and morceau.endswith("`"):
            sortie.append(f"<code>{html.escape(morceau[1:-1])}</code>")
            continue
        m = html.escape(morceau, quote=False)
        # Typographie francaise : jamais de retour a la ligne entre « et le mot,
        # ni devant : ; ! ? ».
        m = m.replace("« ", "« ").replace(" »", " »")
        m = re.sub(r" ([:;!?])(?=\s|$)", " \\1", m)
        m = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", m)
        m = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<em>\1</em>", m)
        m = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)",
                   lambda r: f'<a href="{html.escape(r.group(2))}">{r.group(1)}</a>', m)
        sortie.append(m)
    return "".join(sortie)


def _tableau(lignes: list[str], classe: str) -> str:
    rangees = [[c.strip() for c in l.strip().strip("|").split("|")] for l in lignes]
    entete, alignements, corps = rangees[0], [], rangees[1:]
    if corps and all(_SEPARATEUR.match(c) for c in corps[0]):
        alignements = ["right" if c.endswith(":") else "left" for c in corps[0]]
        corps = corps[1:]
    def style(i: int) -> str:
        return " class='n'" if i < len(alignements) and alignements[i] == "right" else ""
    tete = "".join(f"<th{style(i)}>{_en_ligne(c)}</th>" for i, c in enumerate(entete))
    rangs = "".join(
        "<tr>" + "".join(f"<td{style(i)}>{_en_ligne(c)}</td>" for i, c in enumerate(r))
        + "</tr>" for r in corps)
    return f"<table class='{classe}'><thead><tr>{tete}</tr></thead><tbody>{rangs}</tbody></table>"


def markdown_vers_html(source: str, tableau_infos: bool = True) -> str:
    """`tableau_infos` : mettre en valeur le 1er tableau (celui de la notice)."""
    lignes = source.replace("\r\n", "\n").split("\n")
    sortie: list[str] = []
    paragraphe: list[str] = []
    nb_tableaux = 0

    def vider() -> None:
        if paragraphe:
            sortie.append(f"<p>{_en_ligne(' '.join(paragraphe))}</p>")
            paragraphe.clear()

    i = 0
    while i < len(lignes):
        ligne = lignes[i]
        nu = ligne.strip()
        if not nu:
            vider()
            i += 1
            continue
        if nu == "---":
            vider()
            sortie.append("<hr>")
            i += 1
            continue
        titre = re.match(r"^(#{1,3})\s+(.*)$", nu)
        if titre:
            vider()
            niveau = len(titre.group(1))
            sortie.append(f"<h{niveau}>{_en_ligne(titre.group(2))}</h{niveau}>")
            i += 1
            continue
        if nu.startswith("|"):
            vider()
            bloc = []
            while i < len(lignes) and lignes[i].strip().startswith("|"):
                bloc.append(lignes[i])
                i += 1
            nb_tableaux += 1
            infos = tableau_infos and nb_tableaux == 1
            sortie.append(_tableau(bloc, "infos" if infos else "normal"))
            continue
        if nu.startswith(">"):
            vider()
            bloc = []
            while i < len(lignes) and lignes[i].strip().startswith(">"):
                bloc.append(lignes[i].strip()[1:].strip())
                i += 1
            sortie.append(f"<blockquote><p>{_en_ligne(' '.join(bloc))}</p></blockquote>")
            continue
        puce = _PUCE.match(ligne)
        if puce:
            vider()
            ordonnee = puce.group("marque") != "-"
            elements: list[list[str]] = [[puce.group("texte")]]
            i += 1
            while i < len(lignes):
                suivante = lignes[i]
                autre = _PUCE.match(suivante)
                if autre and (autre.group("marque") != "-") == ordonnee:
                    elements.append([autre.group("texte")])
                elif suivante.startswith("  ") and suivante.strip():
                    elements[-1].append(suivante.strip())
                else:
                    break
                i += 1
            balise = "ol" if ordonnee else "ul"
            sortie.append(f"<{balise}>" + "".join(
                f"<li>{_en_ligne(' '.join(e))}</li>" for e in elements) + f"</{balise}>")
            continue
        paragraphe.append(nu)
        i += 1
    vider()
    return "\n".join(sortie)


STYLE = """
@page { size: A4; margin: 16mm 15mm 18mm 15mm;
  @bottom-right { content: "BudgetBot · page " counter(page) " / " counter(pages);
                  font: 8pt "Segoe UI", sans-serif; color: #6b6b6b; } }
* { box-sizing: border-box; }
html { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
body { font: 10pt/1.45 "Segoe UI", "Helvetica Neue", Arial, sans-serif;
       color: #1f1f1f; margin: 0; }
h1 { font-size: 21pt; line-height: 1.15; margin: 0 0 8pt; color: #0f2f57; }
h2 { font-size: 13pt; margin: 15pt 0 5pt; padding-bottom: 3pt; color: #0f2f57;
     border-bottom: 1.2pt solid #2a78d6; break-after: avoid; }
h3 { font-size: 11pt; margin: 12pt 0 4pt; break-after: avoid; }
p { margin: 0 0 6pt; orphans: 3; widows: 3; }
ul, ol { margin: 0 0 7pt; padding-left: 17pt; }
li { margin: 0 0 3pt; break-inside: avoid; }
hr { border: 0; border-top: 0.8pt solid #d5d5d5; margin: 12pt 0; }
code { font: 9pt Consolas, "Cascadia Mono", monospace; background: #eef1f5;
       padding: 0.5pt 3pt; border-radius: 2pt; overflow-wrap: anywhere; }
blockquote { margin: 7pt 0 9pt; padding: 6pt 10pt; background: #eef4fc;
             border-left: 3pt solid #2a78d6; break-inside: avoid; }
blockquote p { margin: 0; }
table { width: 100%; border-collapse: collapse; margin: 4pt 0 10pt; }
th, td { border: 0.8pt solid #c9ced6; padding: 5pt 7pt; text-align: left;
         vertical-align: top; }
th { background: #f0f3f7; font-weight: 600; }
tr { break-inside: avoid; }
td.n, th.n { text-align: right; }
table.infos { break-inside: avoid; }
table.infos td:first-child { width: 36%; font-weight: 600; background: #f7f9fb; }
table.infos td:last-child { font-size: 10.8pt; }
table.infos code { font-size: 9.6pt; font-weight: 600; background: transparent; padding: 0; }
"""


def page_html(corps: str, titre: str) -> str:
    return ("<!doctype html><html lang='fr'><head><meta charset='utf-8'>"
            f"<title>{html.escape(titre)}</title><style>{STYLE}</style></head>"
            f"<body>{corps}</body></html>")


# ---------------------------------------------------------------------------
# Impression
# ---------------------------------------------------------------------------
def navigateur() -> Path:
    for chemin in NAVIGATEURS:
        if chemin.exists():
            return chemin
    raise SystemExit("Ni Microsoft Edge ni Google Chrome trouve : impossible "
                     "d'imprimer le PDF.")


def imprimer_pdf(document: str, destination: Path) -> Path:
    """Imprime le HTML en PDF, sans fenetre, avec un profil de navigateur jetable.

    Profil jetable : ne touche pas au navigateur de l'utilisateur, et evite
    qu'une fenetre Edge deja ouverte « recupere » la commande sans imprimer.
    Les fichiers temporaires (qui contiennent le prenom et l'identite) sont
    effaces dans tous les cas.
    """
    destination.parent.mkdir(parents=True, exist_ok=True)
    travail = Path(tempfile.mkdtemp(prefix="budgetbot_notice_"))
    try:
        source = travail / "notice.html"
        source.write_text(document, encoding="utf-8")
        temporaire = travail / "notice.pdf"
        commande = [
            str(navigateur()), "--headless=new", "--disable-gpu",
            "--no-first-run", "--no-default-browser-check", "--disable-extensions",
            "--disable-sync", "--disable-background-networking",
            "--disable-component-update", "--disable-default-apps",
            f"--user-data-dir={travail / 'profil'}",
            "--no-pdf-header-footer", "--print-to-pdf-no-header",
            f"--print-to-pdf={temporaire}", source.as_uri(),
        ]
        options = {"creationflags": 0x08000000} if sys.platform == "win32" else {}
        resultat = subprocess.run(commande, capture_output=True, text=True,
                                  timeout=120, **options)
        if not temporaire.exists() or temporaire.stat().st_size < 1000:
            raise SystemExit(
                f"Le navigateur n'a pas produit de PDF (code {resultat.returncode}).\n"
                f"{(resultat.stderr or '').strip()[-600:]}")
        shutil.copyfile(temporaire, destination)
        return destination
    finally:
        shutil.rmtree(travail, ignore_errors=True)


# ---------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    analyseur = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    analyseur.add_argument("--profil", metavar="CLE",
                           help="remplir le tableau pour ce profil")
    analyseur.add_argument("--aide", default="",
                           help="à qui demander de l'aide (nom, téléphone...)")
    analyseur.add_argument("--sortie", help="chemin du PDF (défaut : voir ci-dessus)")
    analyseur.add_argument("--source",
                           help="autre document Markdown à convertir tel quel "
                                "(ex. docs/INSTALLATION.md)")
    args = analyseur.parse_args(argv)

    if args.source:
        if args.profil:
            print("  --source et --profil ne se combinent pas.")
            return 2
        source = Path(args.source)
        destination = Path(args.sortie) if args.sortie else source.with_suffix(".pdf")
        texte = source.read_text(encoding="utf-8")
        titre = next((l[2:].strip() for l in texte.splitlines() if l.startswith("# ")),
                     source.stem)
        imprimer_pdf(page_html(markdown_vers_html(texte, tableau_infos=False), titre),
                     destination)
        print(f"  PDF : {destination}")
        return 0

    source = SOURCE.read_text(encoding="utf-8")

    if args.profil:
        sys.path.insert(0, str(RACINE))
        from budgetbot import profils

        try:
            profil = profils.trouver(args.profil)
        except profils.ErreurProfil as exc:
            print(f"  {exc}")
            return 1
        if profil.principal:
            print("  La notice remplie sert aux AUTRES profils : choisis le leur.")
            return 1
        if not profil.acces_distant or not profil.utilisateurs:
            print(f"  L'accès distant du profil « {profil.cle} » est désactivé : "
                  f"la personne ne pourrait pas se connecter. Ajoute son identité "
                  f"Tailscale dans {profil.chemin_config} d'abord.")
            return 1
        adresse = profils.adresse_tailnet(profil)
        tailnet = profils.nom_du_tailnet()
        if not adresse or not tailnet:
            print("  Tailscale ne répond pas : impossible de connaître l'adresse "
                  "et le nom du tailnet. Lance Tailscale puis recommence.")
            return 1
        source = remplir(source, {
            "Ton prénom": profil.nom,
            "Adresse de BudgetBot": f"`{adresse}`",
            "Identité Tailscale": ", ".join(profil.utilisateurs),
            "Nom du tailnet": tailnet,
            "À qui demander": args.aide,
        }, profil.nom)
        destination = Path(args.sortie) if args.sortie else (
            profil.dossier / f"Notice BudgetBot - {profil.nom}.pdf")
        titre = f"BudgetBot — notice de {profil.nom}"
    else:
        destination = Path(args.sortie) if args.sortie else SORTIE_VIERGE
        titre = "BudgetBot — notice d'utilisation"

    corps = markdown_vers_html(source)
    imprimer_pdf(page_html(corps, titre), destination)
    print(f"  PDF : {destination}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
