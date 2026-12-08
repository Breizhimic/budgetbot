"""Interface web locale de validation et de consultation.

Serveur Flask lie a 127.0.0.1 uniquement : la page n'est accessible que depuis
cette machine. Aucun CDN, aucune police distante, aucun script externe --
la feuille de style et le peu de JavaScript sont servis par ce fichier.

Ecrans :
  /              tableau de bord du mois (alertes, totaux, acces rapides)
  /importer      depot d'un CSV, apercu du format detecte, confirmation
  /valider       validation / correction des categorisations  <- l'ecran cle
  /rapport/<m>   bilan du mois : rapport complet avec graphiques
  /regles        regles apprises, avec suppression

L'interface se suffit a elle-meme : importer, trier, consulter le bilan se font
sans repasser par le terminal.
"""

from __future__ import annotations

import hashlib
import html
import json
import shutil
import socket
import tempfile
import threading
import webbrowser
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from flask import (Flask, Response, abort, redirect, render_template_string,
                   request, send_file, url_for)
from werkzeug.utils import secure_filename

from . import (apprentissage, budget as mod_budget, categorisation, icone, ingestion,
               rapport as mod_rapport, reglages, sauvegarde, stockage,
               virements_internes)
from .budget import STATUT_ALERTE, STATUT_WARNING
from .configuration import (CATEGORIE_DEFAUT, MOIS_VALIDE, RACINE, Config,
                            dossier_imports, dossier_rapports)
from .ingestion import ErreurIngestion

FEUILLE_STYLE = """
:root {
  color-scheme: light dark;
  --surface: #fcfcfb;
  --plan: #f9f9f7;
  --ink: #0b0b0b;
  --ink2: #52514e;
  --muted: #898781;
  --grille: #e1e0d9;
  --bord: rgba(11,11,11,.10);
  --accent: #2a78d6;
  --good: #0ca30c;
  --warn: #fab219;
  --crit: #d03b3b;
  /* Graphiques : contexte gris, et les deux nuances d'une meme teinte pour
     comparer A et B (validees : rampe ordinale, contraste >= 2:1). */
  --serie-fond: #c3c2b7;
  --serie-a: #86b6ef;
  --serie-b: #2a78d6;
}
@media (prefers-color-scheme: dark) {
  :root {
    --serie-fond: #52514e;
    --serie-a: #1c5cab;
    --serie-b: #86b6ef;
    --surface: #1a1a19;
    --plan: #0d0d0d;
    --ink: #ffffff;
    --ink2: #c3c2b7;
    --muted: #898781;
    --grille: #2c2c2a;
    --bord: rgba(255,255,255,.10);
    --accent: #3987e5;
  }
}
* { box-sizing: border-box; }
/* -- graphiques interactifs (SVG dessine par script.js) -------------------- */
.graphe { position: relative; touch-action: pan-y; outline: none; min-height: 60px; }
.graphe:focus-visible { box-shadow: 0 0 0 2px var(--accent); border-radius: 6px; }
.svg-graphe { display: block; width: 100%; height: auto; overflow: visible;
              font-family: inherit; }
.svg-graphe .grille { stroke: var(--grille); stroke-width: 1; }
.svg-graphe .axe-zero { stroke: var(--muted); stroke-width: 1; }
.svg-graphe .graduation { fill: var(--muted); font-size: 11px;
                          font-variant-numeric: tabular-nums; }
.svg-graphe .ligne-contexte { fill: none; stroke: var(--serie-fond); stroke-width: 1.25;
                              stroke-linejoin: round; stroke-linecap: round; }
.svg-graphe .ligne-choisie { fill: none; stroke-width: 2; stroke-linejoin: round;
                             stroke-linecap: round; }
.svg-graphe .point-anneau { stroke: var(--surface); stroke-width: 2; }
.svg-graphe .etiquette-fin { fill: var(--ink2); font-size: 11px; font-weight: 600;
                             font-variant-numeric: tabular-nums; }
.svg-graphe .curseur { stroke: var(--muted); stroke-width: 1; }
.svg-graphe .trait-en-cours { stroke-dasharray: 4 4; }
.svg-graphe .ligne-contexte-point { fill: var(--serie-fond); }
.svg-graphe .haltere-lien { stroke: var(--serie-fond); stroke-width: 2; stroke-linecap: round; }
.svg-graphe .serie-a { fill: var(--serie-a); }
.svg-graphe .serie-b { fill: var(--serie-b); }
.svg-graphe .nom-ligne { fill: var(--ink2); font-size: 12px; }
.svg-graphe .rang-survole { fill: var(--grille); }
.infobulle { position: absolute; z-index: 5; min-width: 190px; max-width: 290px;
             background: var(--surface); color: var(--ink); border: 1px solid var(--bord);
             border-radius: 8px; box-shadow: 0 6px 20px rgba(0,0,0,.18);
             padding: 8px 10px; font-size: 12px; pointer-events: none; }
.ib-titre { font-weight: 650; margin-bottom: 6px; }
.ib-ligne, .ib-total { display: flex; align-items: center; gap: 8px; padding: 1px 0; }
.ib-cle { width: 12px; height: 2px; border-radius: 1px; flex: none; }
.ib-valeur { font-weight: 600; font-variant-numeric: tabular-nums;
             min-width: 96px; text-align: right; flex: none; }
.ib-nom { color: var(--ink2); }
.ib-fort .ib-valeur { font-size: 13px; }
.ib-total { border-top: 1px solid var(--bord); margin-top: 5px; padding-top: 5px; }
.ib-vide { color: var(--muted); }
/* Bandeau de lecture : remplace la bulle sur telephone (voir plus bas). */
.lecture { display: none; }
.lecture .ib-titre { margin-bottom: 2px; }
.graphe-titre { font-weight: 600; margin-bottom: 2px; }
.choix-series { display: flex; flex-wrap: wrap; gap: 6px; margin: 4px 0 12px; }
.pastille-serie { font: inherit; font-size: 12px; display: inline-flex; align-items: center;
                  gap: 6px; padding: 4px 10px; border-radius: 999px; cursor: pointer;
                  border: 1px solid var(--bord); background: transparent; color: var(--ink2); }
.pastille-serie[aria-pressed="true"] { color: var(--ink); border-color: var(--ink2);
                                       font-weight: 600; }
.pastille-serie .puce { margin: 0; }
.legende { display: flex; gap: 18px; flex-wrap: wrap; font-size: 12px; color: var(--ink2);
           margin: 0 0 8px; }
.legende .rond { display: inline-block; width: 10px; height: 10px; border-radius: 50%;
                 margin-right: 6px; vertical-align: -1px; }
details.valeurs-exactes summary { cursor: pointer; color: var(--accent); font-size: 13px;
                                  margin-top: 10px; }
.defile-x { overflow-x: auto; margin-top: 8px; }
/* Ce conteneur defile : l'en-tete colle sous celui de la page (top: 52px) s'y
   decalerait et cacherait la premiere ligne. Seule la premiere colonne reste
   collee, a gauche, pour garder le nom de la categorie en vue. */
.defile-x th { position: static; }
.defile-x tr > :first-child { position: sticky; left: 0; top: auto; z-index: 1;
                              background: var(--surface); }
.defile-x th[scope=row] { white-space: nowrap; font-weight: 500; }
.bouton-croix { font: inherit; font-size: 11px; line-height: 1; padding: 2px 5px;
                margin-left: 2px; border-radius: 6px; cursor: pointer;
                border: 1px solid var(--bord); background: transparent; color: var(--muted); }
.bouton-croix:hover { color: var(--crit); border-color: var(--crit); }
.comparer-form { display: flex; gap: 10px; align-items: flex-end; flex-wrap: wrap;
                 margin: 6px 0 14px; }
.comparer-form label { display: flex; flex-direction: column; gap: 4px; font-size: 12px;
                       color: var(--muted); }
.comparer-form select { font: inherit; font-size: 14px; padding: 6px 8px; border-radius: 8px;
                        border: 1px solid var(--bord); background: var(--surface);
                        color: var(--ink); }
body {
  margin: 0;
  padding: 0 0 80px;
  background: var(--plan);
  color: var(--ink);
  font: 14px/1.55 system-ui, -apple-system, "Segoe UI", sans-serif;
}
header {
  background: var(--surface);
  border-bottom: 1px solid var(--bord);
  /* Hauteur FIXE : l'offset du <th> collant ci-dessous en depend. */
  height: 52px;
  padding: 0 24px;
  display: flex;
  align-items: center;
  gap: 22px;
  position: sticky;
  top: 0;
  z-index: 10;
}
header .marque { font-weight: 650; letter-spacing: -.01em; }
header nav a {
  color: var(--ink2);
  text-decoration: none;
  font-size: 13px;
  margin-right: 16px;
}
header nav a:hover { color: var(--accent); }
header nav a.actif { color: var(--accent); font-weight: 600; }
main { max-width: 1180px; margin: 0 auto; padding: 26px 24px; }
h1 { font-size: 22px; margin: 0 0 6px; letter-spacing: -.01em; }
h2 {
  font-size: 13px;
  text-transform: uppercase;
  letter-spacing: .07em;
  color: var(--muted);
  margin: 30px 0 12px;
}
.meta { color: var(--muted); font-size: 12px; margin-bottom: 20px; }
.carte {
  background: var(--surface);
  border: 1px solid var(--bord);
  border-radius: 10px;
  padding: 18px;
  margin-bottom: 14px;
}
.tuiles {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(148px, 1fr));
  gap: 12px;
}
.tuile {
  background: var(--surface);
  border: 1px solid var(--bord);
  border-radius: 10px;
  padding: 14px 16px;
}
.tuile .k {
  color: var(--muted);
  font-size: 11px;
  text-transform: uppercase;
  letter-spacing: .06em;
}
.tuile .v { font-size: 21px; margin-top: 5px; }
table {
  border-collapse: collapse;
  width: 100%;
  font-size: 13px;
  font-variant-numeric: tabular-nums;
}
th {
  text-align: left;
  color: var(--muted);
  font-weight: 600;
  font-size: 11px;
  text-transform: uppercase;
  letter-spacing: .05em;
  border-bottom: 1px solid var(--grille);
  padding: 9px 10px;
  /* Colle juste sous l'en-tete de page (52 px). Le conteneur ne doit PAS
     avoir d'overflow, sinon le collage se fait par rapport a lui et des
     lignes passent au-dessus. */
  position: sticky;
  top: 52px;
  z-index: 5;
  background: var(--surface);
}
td {
  padding: 7px 10px;
  border-bottom: 1px solid var(--grille);
  color: var(--ink2);
}
td.n, th.n { text-align: right; white-space: nowrap; }
tbody tr:hover td { background: rgba(128,128,128,.06); }
tr.groupe-alt td { background: rgba(128,128,128,.03); }
.libelle {
  color: var(--ink);
  max-width: 420px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.negatif { color: var(--crit); }
.positif { color: var(--good); }
.puce {
  display: inline-block;
  width: 9px;
  height: 9px;
  border-radius: 2px;
  margin-right: 8px;
  vertical-align: middle;
}
.badge {
  font-size: 11px;
  padding: 2px 8px;
  border-radius: 999px;
  border: 1px solid var(--bord);
  color: var(--muted);
  white-space: nowrap;
}
.b-appris { color: var(--good); border-color: var(--good); }
.b-regle { color: var(--accent); border-color: var(--accent); }
.b-ml { color: var(--ink2); border-color: var(--warn); }
.b-defaut { color: var(--crit); border-color: var(--crit); }
.b-alerte { color: var(--crit); border-color: var(--crit); }
.b-warning { color: var(--ink2); border-color: var(--warn); }
.b-ok { color: var(--good); border-color: var(--good); }
select, input[type=text] {
  font: inherit;
  font-size: 13px;
  padding: 4px 7px;
  border-radius: 6px;
  border: 1px solid var(--bord);
  background: var(--plan);
  color: var(--ink);
  min-width: 140px;
}
select.modifie { border-color: var(--accent); box-shadow: 0 0 0 2px rgba(42,120,214,.18); }
.bouton {
  font: inherit;
  font-size: 13px;
  font-weight: 600;
  padding: 9px 18px;
  border-radius: 8px;
  border: 1px solid var(--accent);
  background: var(--accent);
  color: #fff;
  cursor: pointer;
}
.bouton.secondaire { background: transparent; color: var(--ink2); border-color: var(--bord); }
.bouton:hover { filter: brightness(1.07); }
.barre-actions {
  position: sticky;
  bottom: 0;
  z-index: 6;               /* au-dessus des cellules collantes des tableaux */
  background: var(--surface);
  border-top: 1px solid var(--bord);
  padding: 13px 24px;
  display: flex;
  gap: 12px;
  align-items: center;
  margin: 0 -24px -80px;
  flex-wrap: wrap;
}
.banniere {
  border-left: 3px solid var(--warn);
  background: var(--surface);
  border-radius: 0 8px 8px 0;
  padding: 12px 16px;
  margin-bottom: 18px;
  color: var(--ink2);
  font-size: 13px;
}
.banniere.ok { border-left-color: var(--good); }
.jauge {
  height: 6px;
  background: var(--grille);
  border-radius: 3px;
  overflow: hidden;
  min-width: 90px;
}
.jauge span { display: block; height: 100%; border-radius: 3px; }
label.option { font-size: 13px; color: var(--ink2); cursor: pointer; }
code {
  background: var(--plan);
  border: 1px solid var(--bord);
  border-radius: 4px;
  padding: 1px 5px;
  font-size: 12px;
}
.vide { color: var(--muted); padding: 26px; text-align: center; }
.champs { display: flex; gap: 14px; flex-wrap: wrap; align-items: flex-end; }
.champs label { display: flex; flex-direction: column; gap: 4px;
  font-size: 12px; color: var(--muted); }
input[type=number] {
  font: inherit; font-size: 13px; padding: 4px 7px; border-radius: 6px;
  border: 1px solid var(--bord); background: var(--plan); color: var(--ink);
  width: 110px;
}
input[type=number]:disabled, select:disabled {
  opacity: .45;
}
input[type=color] {
  width: 34px; height: 28px; padding: 0 2px; border: 1px solid var(--bord);
  border-radius: 6px; background: var(--plan); cursor: pointer;
}
.bouton.danger { background: transparent; color: var(--crit); border-color: var(--bord); }
a.lien-cat { color: inherit; text-decoration: none; border-bottom: 1px dotted var(--muted); }
a.lien-cat:hover { color: var(--accent); border-bottom-color: var(--accent); }
a.tuile.lien { display: block; color: inherit; text-decoration: none; }
a.tuile.lien:hover { border-color: var(--accent); }
.tuile .s { font-size: 11px; color: var(--muted); margin-top: 3px; }

/* ---- iPhone / petits ecrans ------------------------------------------- */
@media (max-width: 760px) {
  header {
    gap: 10px;
    padding: 0 12px;
    padding-left: max(12px, env(safe-area-inset-left));
    padding-right: max(12px, env(safe-area-inset-right));
  }
  header .marque { display: none; }
  header nav {
    display: flex;
    overflow-x: auto;
    -webkit-overflow-scrolling: touch;
    scrollbar-width: none;
    white-space: nowrap;
  }
  header nav::-webkit-scrollbar { display: none; }
  header nav a { margin-right: 16px; font-size: 14px; }
  main { padding: 16px 12px 24px; }
  h1 { font-size: 20px; }
  .tuiles { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
  .tuile { padding: 10px 12px; }
  .tuile .v { font-size: 17px; }
  /* Pas d'en-tete colle ici : les tableaux doivent pouvoir defiler lateralement. */
  th { position: static; }
  /* Graphique d'evolution : la bulle couvrirait tout le trace. La valeur lue
     s'affiche dans le bandeau au-dessus, hauteur reservee (rien ne saute). */
  .avec-lecture .infobulle { display: none !important; }
  .lecture { display: block; min-height: 66px; margin: 0 0 6px; font-size: 13px; }
  .carte { overflow-x: auto; padding: 14px; }
  /* Sous 16 px, Safari zoome a chaque saisie. */
  input, select, textarea { font-size: 16px !important; }
  .libelle { max-width: none; white-space: normal; }
  .barre-actions {
    margin: 0 -12px -24px;
    padding: 12px;
    padding-bottom: calc(12px + env(safe-area-inset-bottom));
  }
  iframe.rapport { border-radius: 8px; }

  /* Validation : une carte par operation au lieu d'un tableau de 6 colonnes */
  table.cartes-mobile thead { display: none; }
  table.cartes-mobile, table.cartes-mobile tbody { display: block; }
  table.cartes-mobile tr {
    display: grid;
    grid-template-columns: 30px minmax(0, 1fr) auto;
    grid-template-areas:
      "coche date montant"
      "coche libelle libelle"
      "coche cat source"
      "coche compter action";
    gap: 6px 8px;
    padding: 12px;
    border-bottom: 1px solid var(--grille);
    align-items: center;
  }
  table.cartes-mobile td { display: block; padding: 0; border: 0; background: none !important; }
  table.cartes-mobile .c-coche { grid-area: coche; align-self: start; padding-top: 2px; }
  table.cartes-mobile .c-coche input { width: 20px; height: 20px; }
  table.cartes-mobile .c-date { grid-area: date; font-size: 12px; color: var(--muted); }
  table.cartes-mobile .c-montant { grid-area: montant; font-weight: 600; }
  table.cartes-mobile .c-libelle { grid-area: libelle; color: var(--ink); }
  table.cartes-mobile .c-cat { grid-area: cat; }
  table.cartes-mobile .c-cat select { width: 100%; min-width: 0; }
  table.cartes-mobile .c-source { grid-area: source; }
  table.cartes-mobile.sans-coche tr {
    grid-template-columns: minmax(0, 1fr) auto;
    grid-template-areas:
      "date montant"
      "libelle libelle"
      "cat source"
      "compter action";
  }
  table.cartes-mobile .c-compter { grid-area: compter; }
  /* Cartes : rien a garder colle a gauche. */
  .defile-x table.cartes-mobile tr > :first-child { position: static; }
  table.cartes-mobile .c-action { grid-area: action; text-align: right; }
}
.bouton.petit { padding: 4px 10px; font-size: 12px; font-weight: 500; }
/* Operation non comptee : affichee, mais hors de tous les chiffres. */
tr.non-comptee td:not(.c-compter):not(.c-action) { opacity: .5; }
tr.non-comptee .c-montant { text-decoration: line-through; }
.c-compter label { display: inline-flex; align-items: center; gap: 6px; font-size: 12px;
                   color: var(--ink2); white-space: nowrap; cursor: pointer; }
.periodes { display: flex; flex-direction: column; gap: 8px; margin: 6px 0 20px; }
.periodes .rang { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }
.periodes a, .periodes span.pastille {
  font-size: 12px;
  padding: 3px 10px;
  border-radius: 999px;
  border: 1px solid var(--bord);
  color: var(--ink2);
  text-decoration: none;
  background: var(--surface);
  white-space: nowrap;
}
.periodes a:hover { border-color: var(--accent); color: var(--accent); }
.periodes .actif {
  background: var(--accent);
  border-color: var(--accent);
  color: #fff !important;
  font-weight: 600;
}
.periodes .rang .titre-rang { font-size: 11px; color: var(--muted); min-width: 52px; }
.depot {
  display: flex;
  gap: 14px;
  align-items: center;
  flex-wrap: wrap;
}
.depot input[type=file] {
  font: inherit;
  font-size: 13px;
  flex: 1;
  min-width: 240px;
  padding: 16px;
  border: 1px dashed var(--bord);
  border-radius: 8px;
  background: var(--plan);
  color: var(--ink2);
  cursor: pointer;
}
.erreur {
  white-space: pre-wrap;
  font-size: 12.5px;
  line-height: 1.5;
  color: var(--ink2);
  background: var(--plan);
  border: 1px solid var(--bord);
  border-left: 3px solid var(--crit);
  border-radius: 0 6px 6px 0;
  padding: 12px 14px;
  margin: 12px 0 0;
  overflow-x: auto;
}
iframe.rapport {
  width: 100%;
  min-height: 640px;
  border: 1px solid var(--bord);
  border-radius: 10px;
  background: var(--surface);
  display: block;
}
"""

SCRIPT = """
// Propagation : corriger un commercant corrige toutes ses lignes en attente.
document.addEventListener('change', function (e) {
  if (!e.target.matches('select[data-sig]')) return;
  e.target.classList.add('modifie');
  var propager = document.getElementById('propager');
  if (!propager || !propager.checked) return;
  var sig = e.target.dataset.sig;
  if (!sig) return;
  document.querySelectorAll('select[data-sig="' + CSS.escape(sig) + '"]')
    .forEach(function (autre) {
      if (autre !== e.target) {
        autre.value = e.target.value;
        autre.classList.add('modifie');
      }
    });
});

function cocher(mode) {
  document.querySelectorAll('input.ligne').forEach(function (c) {
    if (mode === 'tout') c.checked = true;
    else if (mode === 'rien') c.checked = false;
    else if (mode === 'sures') c.checked = (c.dataset.sur === '1');
  });
  compter();
}

function compter() {
  var n = document.querySelectorAll('input.ligne:checked').length;
  var cible = document.getElementById('compteur');
  if (cible) cible.textContent = n + ' ligne(s) sélectionnée(s)';
}

document.addEventListener('change', function (e) {
  if (e.target.matches('input.ligne')) compter();
});
document.addEventListener('DOMContentLoaded', compter);

// Reglages : un budget retape (meme a la valeur affichee) compte comme modifie,
// pour pouvoir l'appliquer a partir d'un autre mois.
document.addEventListener('input', function (e) {
  var champ = e.target;
  if (!champ.name || champ.name.indexOf('budget__') !== 0 || !champ.form) { return; }
  var marque = champ.form.querySelector('input[name="touche__' + champ.name.slice(8) + '"]');
  if (marque) { marque.value = '1'; }
});

// Copie hors ligne : l'effacer de CET appareil, tout de suite.
function effacerCopie() {
  if (!('caches' in window)) { alert('Aucune copie sur cet appareil.'); return; }
  caches.delete('budgetbot-donnees').then(function (efface) {
    alert(efface ? 'Copie hors ligne effacée de cet appareil.'
                 : 'Aucune copie sur cet appareil.');
  });
}

// Application installable (ecran d'accueil du telephone). Le service worker ne
// garde des pages avec des chiffres que si la copie hors ligne est activee.
if ('serviceWorker' in navigator) {
  window.addEventListener('load', function () {
    navigator.serviceWorker.register('/sw.js').catch(function () {});
  });
}

// Le rapport est servi dans une iframe de meme origine : on l'ajuste a son
// contenu pour eviter une double barre de defilement.
function ajusterRapport() {
  var cadre = document.querySelector('iframe.rapport');
  if (!cadre) return;
  try {
    var h = cadre.contentDocument.body.scrollHeight;
    if (h > 0) cadre.style.height = (h + 32) + 'px';
  } catch (e) { /* rien a faire : on garde la hauteur par defaut */ }
}
window.addEventListener('load', function () {
  var cadre = document.querySelector('iframe.rapport');
  if (!cadre) return;
  cadre.addEventListener('load', ajusterRapport);
  ajusterRapport();
  window.addEventListener('resize', ajusterRapport);
});

// ---------------------------------------------------------------------------
// Graphiques interactifs : evolution par mois, comparaison de deux periodes.
// Aucune bibliotheque : SVG dessine ici. Valeur exacte au doigt, a la souris
// ou au clavier (fleches) ; et toujours un tableau des valeurs exactes a cote,
// pour que rien ne soit cache derriere le survol.
// ---------------------------------------------------------------------------
(function () {
  var NS = 'http://www.w3.org/2000/svg';
  var sombre = window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null;

  function svgEl(nom, attributs, parent) {
    var n = document.createElementNS(NS, nom);
    for (var k in attributs) { n.setAttribute(k, attributs[k]); }
    if (parent) parent.appendChild(n);
    return n;
  }
  function htmlEl(nom, classe, parent, texte) {
    var n = document.createElement(nom);
    if (classe) n.className = classe;
    if (texte !== undefined) n.textContent = texte;
    if (parent) parent.appendChild(n);
    return n;
  }
  // Signe bancaire, comme le reste de BudgetBot : + entre, - sorti.
  function montant(v, devise) {
    if (v === null || v === undefined) return '—';
    var r = Math.round(v * 100) / 100;
    if (r === 0) r = 0;
    var t = Math.abs(r).toLocaleString('fr-FR', {minimumFractionDigits: 2,
                                                 maximumFractionDigits: 2});
    return (r > 0 ? '+' : (r < 0 ? '-' : '')) + t + ' ' + devise;
  }
  function entier(v) { return (Math.round(v) || 0).toLocaleString('fr-FR'); }
  function graduations(min, max, n) {
    if (!(max > min)) { max = min + 1; }
    var brut = (max - min) / n;
    var p = Math.pow(10, Math.floor(Math.log10(brut)));
    // Etiquettes en euros entiers : un pas de 0,5 donnerait « 0 1 1 2 2 ».
    var pas = Math.max(1, [1, 2, 2.5, 5, 10].map(function (f) { return f * p; })
      .filter(function (s) { return s >= brut; })[0]);
    var debut = Math.floor(min / pas) * pas, fin = Math.ceil(max / pas) * pas;
    var t = [];
    for (var v = debut; v <= fin + pas / 2; v += pas) { t.push(Math.round(v * 100) / 100); }
    return t;
  }
  function couleur(serie) {
    return (sombre && sombre.matches) ? serie.couleur_sombre : serie.couleur;
  }
  function lire(bloc) {
    var source = bloc.querySelector('script.donnees-graphe');
    try { return JSON.parse(source.textContent); } catch (e) { return null; }
  }
  function infobulle(zone) {
    var b = htmlEl('div', 'infobulle', zone);
    b.setAttribute('role', 'status');
    b.hidden = true;
    return b;
  }
  // A cote du point, a droite ou a gauche. Si la place manque (telephone) et
  // qu'une ligne est lue (comparaison) : sous cette ligne, ou au-dessus quand
  // elle est en bas. La bulle ne cache jamais ce qu'on est en train de lire.
  function placer(bulle, zone, x, y, rang) {
    bulle.hidden = false;
    // Mesurer depuis le bord gauche : laissee a son ancienne place, la bulle est
    // bridee par le bord droit et parait plus etroite qu'elle ne le sera.
    bulle.style.left = '0px';
    bulle.style.top = '0px';
    var largeur = zone.clientWidth, w = bulle.offsetWidth, h = bulle.offsetHeight;
    var gauche = x + 14, haut = Math.max(0, y - h / 2);
    if (rang && largeur < 2 * w + 30) {
      gauche = Math.max(4, Math.min(largeur - w - 4, x - w / 2));
      haut = (rang.bas + 6 + h <= zone.clientHeight || rang.haut < h + 6)
        ? rang.bas + 6 : rang.haut - h - 6;
    } else if (gauche + w > largeur - 4) {
      gauche = Math.max(4, x - w - 14);
    }
    bulle.style.left = gauche + 'px';
    bulle.style.top = haut + 'px';
  }
  function ligneBulle(bulle, couleurCle, valeur, nom, fort) {
    var l = htmlEl('div', 'ib-ligne' + (fort ? ' ib-fort' : ''), bulle);
    htmlEl('span', 'ib-cle', l).style.background = couleurCle;
    htmlEl('span', 'ib-valeur', l, valeur);
    htmlEl('span', 'ib-nom', l, nom);
  }
  function tronquer(texte, largeurMax) {
    var chaine = texte.textContent;
    while (chaine.length > 3 && texte.getComputedTextLength() > largeurMax) {
      chaine = chaine.slice(0, -1);
      texte.textContent = chaine + '…';
    }
  }
  function ecouterTaille(dessiner) {
    var attente = null;
    window.addEventListener('resize', function () {
      if (attente) { cancelAnimationFrame(attente); }
      attente = requestAnimationFrame(dessiner);
    });
    if (sombre && sombre.addEventListener) { sombre.addEventListener('change', dessiner); }
  }
  // Au doigt, la bulle reste affichee une fois le doigt leve, pour etre lue.
  // Elle se ferme des que la page defile (le navigateur annule alors le
  // pointeur) ou qu'on touche ailleurs. A la souris : en quittant le graphique.
  function fermerAuBesoin(zone, cacher) {
    zone.addEventListener('pointerleave', function (e) {
      if (e.pointerType === 'mouse') { cacher(); }
    });
    zone.addEventListener('pointercancel', cacher);
    document.addEventListener('pointerdown', function (e) {
      if (!zone.contains(e.target)) { cacher(); }
    }, true);
  }

  // -- Evolution par mois : une categorie en couleur, les autres en gris ------
  function evolution(bloc) {
    var d = lire(bloc);
    if (!d || !d.mois.length || !d.series.length) { return; }
    var devise = bloc.dataset.devise || 'EUR';
    var zone = bloc.querySelector('.graphe');
    var choix = bloc.querySelector('.choix-series');
    var titre = bloc.querySelector('.graphe-titre');
    var memoire = 'budgetbot-evolution';
    // Par defaut : la plus grosse DEPENSE (un versement d'epargne ponctuel
    // n'est pas ce qu'on suit d'abord).
    var choisie = (d.series.filter(function (s) { return s.type === 'depense'; })[0]
                   || d.series[0]).cle;
    try {
      var retenue = localStorage.getItem(memoire);
      if (retenue && d.series.some(function (s) { return s.cle === retenue; })) { choisie = retenue; }
    } catch (e) { /* stockage indisponible : premiere categorie */ }
    var indice = null, svg = null, geo = null;
    var bulle = infobulle(zone);
    // Mois en cours (pas encore fini) : signale sur la courbe et a la lecture.
    var iCours = (d.en_cours && d.mois[d.mois.length - 1] === d.en_cours.mois)
      ? d.mois.length - 1 : -1;
    // Telephone : la bulle couvrirait tout le trace. La valeur lue s'affiche
    // dans ce bandeau, au-dessus du graphique (la feuille de style choisit).
    bloc.classList.add('avec-lecture');
    var lecture = htmlEl('div', 'lecture');
    lecture.setAttribute('role', 'status');
    zone.parentNode.insertBefore(lecture, zone);
    function lectureVide() {
      lecture.textContent = '';
      htmlEl('div', 'ib-vide', lecture,
             'Touche le graphique et glisse le doigt : la valeur de chaque mois s’affiche ici.');
    }
    lectureVide();

    d.series.forEach(function (s) {
      var b = htmlEl('button', 'pastille-serie', choix);
      b.type = 'button';
      b.dataset.cle = s.cle;
      htmlEl('span', 'puce', b);
      htmlEl('span', '', b, s.libelle);
      b.addEventListener('click', function () {
        choisie = s.cle;
        try { localStorage.setItem(memoire, s.cle); } catch (e) { /* sans importance */ }
        dessiner();
      });
    });

    function serieChoisie() {
      return d.series.filter(function (s) { return s.cle === choisie; })[0] || d.series[0];
    }

    function dessiner() {
      var serie = serieChoisie();
      Array.prototype.forEach.call(choix.querySelectorAll('button'), function (b) {
        var s = d.series.filter(function (x) { return x.cle === b.dataset.cle; })[0];
        b.setAttribute('aria-pressed', s.cle === serie.cle ? 'true' : 'false');
        b.querySelector('.puce').style.background = couleur(s);
      });
      titre.textContent = serie.libelle + ' — argent sorti par mois';
      var largeur = Math.max(280, zone.clientWidth), hauteur = 250;
      var marge = {g: 54, d: 20, h: 24, b: 30};
      var w = largeur - marge.g - marge.d, h = hauteur - marge.h - marge.b;
      // Echelle de la categorie CHOISIE : une autre, dix fois plus grosse, ne
      // l'ecrase pas contre l'axe. Les courbes grises qui depassent sont coupees
      // au cadre ; leurs valeurs restent dans l'infobulle et le tableau.
      var valeurs = [0];
      serie.valeurs.forEach(function (v) { if (v !== null) { valeurs.push(v); } });
      var ticks = graduations(Math.min.apply(null, valeurs), Math.max.apply(null, valeurs), 4);
      var ymin = ticks[0], ymax = ticks[ticks.length - 1];
      var n = d.mois.length;
      function X(i) { return marge.g + (n === 1 ? w / 2 : i * w / (n - 1)); }
      function Y(v) { return marge.h + h - (v - ymin) / (ymax - ymin) * h; }

      if (svg) { svg.remove(); }
      svg = svgEl('svg', {width: largeur, height: hauteur,
                          viewBox: '0 0 ' + largeur + ' ' + hauteur, 'class': 'svg-graphe',
                          role: 'img', 'aria-label': titre.textContent
                            + '. Valeurs exactes dans le tableau sous le graphique.'});
      zone.insertBefore(svg, bulle);
      ticks.forEach(function (t) {
        svgEl('line', {x1: marge.g, x2: marge.g + w, y1: Y(t), y2: Y(t),
                       'class': t === 0 ? 'axe-zero' : 'grille'}, svg);
        // Signe bancaire, comme l'etiquette, la bulle et le tableau : la courbe
        // monte quand il sort plus d'argent, et l'axe lit alors « -900 ».
        svgEl('text', {x: marge.g - 8, y: Y(t) + 4, 'text-anchor': 'end',
                       'class': 'graduation'}, svg).textContent = entier(-t);
      });
      var pas = Math.max(1, Math.ceil(n * 46 / w));
      d.etiquettes.forEach(function (e, i) {
        if (i % pas !== 0 && i !== n - 1) { return; }
        if (i !== n - 1 && i + pas > n - 1 && (n - 1 - i) * w / Math.max(1, n - 1) < 40) { return; }
        svgEl('text', {x: X(i), y: marge.h + h + 20, 'text-anchor': 'middle',
                       'class': 'graduation'}, svg).textContent = e;
      });
      function isole(liste, i) {
        return liste[i] !== null && (i === 0 || liste[i - 1] === null)
          && (i === liste.length - 1 || liste[i + 1] === null);
      }
      // Trace de 0 a fin inclus. Un point sans voisin serait un « M » seul, que
      // SVG ne peint jamais : un segment de longueur nulle, que l'extremite
      // arrondie transforme en point, le rend visible.
      function chemin(liste, fin) {
        var p = '', leve = true;
        for (var i = 0; i <= fin; i++) {
          var v = liste[i];
          if (v === null) { leve = true; continue; }
          var xy = X(i).toFixed(1) + ',' + Y(v).toFixed(1);
          p += (leve ? 'M' : 'L') + xy + (isole(liste, i) ? 'L' + xy : '');
          leve = false;
        }
        return p || 'M0,0';
      }
      // Une courbe, son dernier segment en pointilles si le mois n'est pas fini,
      // et un rond sur chaque mois isole (sans voisin, il serait a peine visible).
      function tracer(liste, parent, classe, trait, rayon) {
        var queue = iCours > 0 && liste[iCours] !== null && liste[iCours - 1] !== null;
        var trace = {d: chemin(liste, queue ? iCours - 1 : n - 1), 'class': classe};
        if (trait) { trace.stroke = trait; }
        svgEl('path', trace, parent);
        if (queue) {
          var pointilles = {d: 'M' + X(iCours - 1).toFixed(1) + ',' + Y(liste[iCours - 1]).toFixed(1)
                               + 'L' + X(iCours).toFixed(1) + ',' + Y(liste[iCours]).toFixed(1),
                            'class': classe + ' trait-en-cours'};
          if (trait) { pointilles.stroke = trait; }
          svgEl('path', pointilles, parent);
        }
        liste.forEach(function (v, i) {
          if (!isole(liste, i)) { return; }
          var rond = {cx: X(i), cy: Y(v), r: rayon, 'class': classe + '-point'};
          if (trait) { rond.fill = trait; }
          svgEl('circle', rond, parent);
        });
      }
      var idCadre = 'cadre-' + Math.random().toString(36).slice(2);
      var defs = svgEl('defs', {}, svg);
      var cadre = svgEl('clipPath', {id: idCadre}, defs);
      svgEl('rect', {x: marge.g - 2, y: marge.h - 2, width: w + 4, height: h + 4}, cadre);
      var contexte = svgEl('g', {'clip-path': 'url(#' + idCadre + ')'}, svg);
      d.series.forEach(function (s) {
        if (s.cle !== serie.cle) { tracer(s.valeurs, contexte, 'ligne-contexte', null, 2); }
      });
      tracer(serie.valeurs, svg, 'ligne-choisie', couleur(serie), 3.5);
      for (var j = n - 1; j >= 0; j--) {
        var v = serie.valeurs[j];
        if (v === null) { continue; }
        svgEl('circle', {cx: X(j), cy: Y(v), r: 4, fill: couleur(serie),
                         'class': 'point-anneau'}, svg);
        var ancre = X(j) > marge.g + w - 70 ? 'end' : (X(j) < marge.g + 70 ? 'start' : 'middle');
        svgEl('text', {x: X(j), y: Y(v) - 10, 'text-anchor': ancre,
                       'class': 'etiquette-fin'}, svg).textContent =
          montant(-v, devise) + (j === iCours ? ' (au ' + d.en_cours.jour + ')' : '');
        break;
      }
      var curseur = svgEl('line', {y1: marge.h, y2: marge.h + h, 'class': 'curseur',
                                   visibility: 'hidden'}, svg);
      var point = svgEl('circle', {r: 5, fill: couleur(serie), 'class': 'point-anneau',
                                   visibility: 'hidden'}, svg);
      geo = {X: X, Y: Y, n: n, marge: marge, w: w, serie: serie,
             curseur: curseur, point: point};
      if (indice !== null) { montrer(indice); }
    }

    function montrer(i) {
      indice = i;
      var serie = geo.serie, x = geo.X(i), v = serie.valeurs[i];
      geo.curseur.setAttribute('x1', x);
      geo.curseur.setAttribute('x2', x);
      geo.curseur.setAttribute('visibility', 'visible');
      if (v !== null) {
        geo.point.setAttribute('cx', x);
        geo.point.setAttribute('cy', geo.Y(v));
        geo.point.setAttribute('visibility', 'visible');
      } else {
        geo.point.setAttribute('visibility', 'hidden');
      }
      var titreMois = d.libelles[i] + (i === iCours
        ? ' — en cours, opérations jusqu’au ' + d.en_cours.jour : '');
      bulle.textContent = '';
      lecture.textContent = '';
      htmlEl('div', 'ib-titre', bulle, titreMois);
      htmlEl('div', 'ib-titre', lecture, titreMois);
      if (v === null) {
        htmlEl('div', 'ib-vide', bulle, 'Aucune opération ce mois-là.');
        htmlEl('div', 'ib-vide', lecture, 'Aucune opération ce mois-là.');
      } else {
        ligneBulle(bulle, couleur(serie), montant(-v, devise), serie.libelle, true);
        d.series.filter(function (s) { return s.cle !== serie.cle; })
          .sort(function (a, b) { return (b.valeurs[i] || 0) - (a.valeurs[i] || 0); })
          .forEach(function (s) {
            ligneBulle(bulle, 'var(--serie-fond)', montant(-(s.valeurs[i] || 0), devise),
                       s.libelle, false);
          });
        var total = d.series.reduce(function (t, s) { return t + (s.valeurs[i] || 0); }, 0);
        var ligneTotal = htmlEl('div', 'ib-total', bulle);
        htmlEl('span', 'ib-cle', ligneTotal);
        htmlEl('span', 'ib-valeur', ligneTotal, montant(-total, devise));
        htmlEl('span', 'ib-nom', ligneTotal, 'Total de ces catégories');
        // Bandeau du telephone, en bref : la categorie choisie et le total.
        ligneBulle(lecture, couleur(serie), montant(-v, devise), serie.libelle, true);
        ligneBulle(lecture, 'transparent', montant(-total, devise), 'Total de ces catégories',
                   false);
      }
      placer(bulle, zone, x * zone.clientWidth / Math.max(280, zone.clientWidth), 90);
    }
    function cacher() {
      indice = null;
      bulle.hidden = true;
      lectureVide();
      if (geo) {
        geo.curseur.setAttribute('visibility', 'hidden');
        geo.point.setAttribute('visibility', 'hidden');
      }
    }
    function suivre(evt) {
      if (!svg) { return; }
      var r = svg.getBoundingClientRect();
      var echelle = r.width ? (Math.max(280, zone.clientWidth) / r.width) : 1;
      var x = (evt.clientX - r.left) * echelle;
      var i = geo.n === 1 ? 0 : Math.round((x - geo.marge.g) / (geo.w / (geo.n - 1)));
      montrer(Math.max(0, Math.min(geo.n - 1, i)));
    }
    zone.addEventListener('pointermove', suivre);
    zone.addEventListener('pointerdown', suivre);
    fermerAuBesoin(zone, cacher);
    zone.addEventListener('keydown', function (e) {
      if (!geo) { return; }
      if (indice === null && ['ArrowLeft', 'ArrowRight', 'Home', 'End'].indexOf(e.key) !== -1) {
        e.preventDefault();
        montrer(e.key === 'Home' ? 0 : geo.n - 1);
        return;
      }
      var i = indice === null ? geo.n - 1 : indice;
      if (e.key === 'ArrowLeft') { i = Math.max(0, i - 1); }
      else if (e.key === 'ArrowRight') { i = Math.min(geo.n - 1, i + 1); }
      else if (e.key === 'Home') { i = 0; }
      else if (e.key === 'End') { i = geo.n - 1; }
      else if (e.key === 'Escape') { cacher(); return; }
      else { return; }
      e.preventDefault();
      montrer(i);
    });
    zone.addEventListener('focus', function () {
      if (indice === null && geo) { montrer(geo.n - 1); }
    });
    zone.addEventListener('blur', cacher);
    dessiner();
    ecouterTaille(dessiner);
  }

  // -- Comparaison : un « haltere » par categorie, A et B sur le meme axe ----
  function comparaison(bloc) {
    var d = lire(bloc);
    if (!d || !d.lignes.length) { return; }
    var devise = bloc.dataset.devise || 'EUR';
    var zone = bloc.querySelector('.graphe');
    var bulle = infobulle(zone);
    var svg = null, geo = null, indice = null;

    function dessiner() {
      var largeur = Math.max(280, zone.clientWidth);
      var colonne = Math.min(150, Math.round(largeur * 0.34));
      var rang = 30, marge = {h: 6, b: 30, d: 18};
      var hauteur = marge.h + d.lignes.length * rang + marge.b;
      var w = largeur - colonne - marge.d;
      var valeurs = [0];
      d.lignes.forEach(function (l) { valeurs.push(l.a, l.b); });
      var ticks = graduations(Math.min.apply(null, valeurs), Math.max.apply(null, valeurs), 4);
      var xmin = ticks[0], xmax = ticks[ticks.length - 1];
      function X(v) { return colonne + (v - xmin) / (xmax - xmin) * w; }
      if (svg) { svg.remove(); }
      svg = svgEl('svg', {width: largeur, height: hauteur,
                          viewBox: '0 0 ' + largeur + ' ' + hauteur, 'class': 'svg-graphe',
                          role: 'img', 'aria-label': 'Comparaison par catégorie, '
                            + d.a.libelle + ' et ' + d.b.libelle
                            + '. Valeurs exactes dans le tableau sous le graphique.'});
      zone.insertBefore(svg, bulle);
      var surligne = svgEl('rect', {x: 0, width: largeur, height: rang, rx: 6,
                                    'class': 'rang-survole', visibility: 'hidden'}, svg);
      ticks.forEach(function (t) {
        svgEl('line', {x1: X(t), x2: X(t), y1: marge.h, y2: hauteur - marge.b,
                       'class': t === 0 ? 'axe-zero' : 'grille'}, svg);
        svgEl('text', {x: X(t), y: hauteur - marge.b + 18, 'text-anchor': 'middle',
                       'class': 'graduation'}, svg).textContent = entier(t);
      });
      d.lignes.forEach(function (l, i) {
        var y = marge.h + i * rang + rang / 2;
        var nom = svgEl('text', {x: colonne - 10, y: y + 4, 'text-anchor': 'end',
                                 'class': 'nom-ligne'}, svg);
        nom.textContent = l.libelle;
        tronquer(nom, colonne - 14);
        svgEl('line', {x1: X(l.a), x2: X(l.b), y1: y, y2: y, 'class': 'haltere-lien'}, svg);
        svgEl('circle', {cx: X(l.a), cy: y, r: 5, 'class': 'point-anneau serie-a'}, svg);
        svgEl('circle', {cx: X(l.b), cy: y, r: 5, 'class': 'point-anneau serie-b'}, svg);
      });
      geo = {rang: rang, marge: marge, surligne: surligne, X: X, largeur: largeur};
      if (indice !== null) { montrer(indice); }
    }
    function montrer(i) {
      indice = i;
      var l = d.lignes[i];
      var y = geo.marge.h + i * geo.rang;
      geo.surligne.setAttribute('y', y);
      geo.surligne.setAttribute('visibility', 'visible');
      bulle.textContent = '';
      htmlEl('div', 'ib-titre', bulle, l.libelle);
      ligneBulle(bulle, 'var(--serie-a)', montant(l.a, devise), d.a.libelle, false);
      ligneBulle(bulle, 'var(--serie-b)', montant(l.b, devise), d.b.libelle, true);
      var ecart = htmlEl('div', 'ib-total', bulle);
      htmlEl('span', 'ib-cle', ecart);
      htmlEl('span', 'ib-valeur', ecart, montant(l.ecart, devise));
      htmlEl('span', 'ib-nom', ecart, 'Écart (B − A)');
      var r = svg.getBoundingClientRect();
      var echelle = geo.largeur ? r.width / geo.largeur : 1;
      placer(bulle, zone, geo.X(Math.max(l.a, l.b)) * echelle, (y + geo.rang / 2) * echelle,
             {haut: y * echelle, bas: (y + geo.rang) * echelle});
    }
    function cacher() {
      indice = null;
      bulle.hidden = true;
      if (geo) { geo.surligne.setAttribute('visibility', 'hidden'); }
    }
    function suivre(evt) {
      if (!svg) { return; }
      var r = svg.getBoundingClientRect();
      var echelle = r.width ? (geo.largeur / r.width) : 1;
      var y = (evt.clientY - r.top) * echelle;
      var i = Math.floor((y - geo.marge.h) / geo.rang);
      if (i < 0 || i >= d.lignes.length) {
        if (evt.pointerType === 'mouse') { cacher(); }
        return;
      }
      montrer(i);
    }
    zone.addEventListener('pointermove', suivre);
    zone.addEventListener('pointerdown', suivre);
    fermerAuBesoin(zone, cacher);
    zone.addEventListener('keydown', function (e) {
      if (indice === null && ['ArrowUp', 'ArrowDown', 'Home', 'End'].indexOf(e.key) !== -1) {
        e.preventDefault();
        montrer(e.key === 'End' ? d.lignes.length - 1 : 0);
        return;
      }
      var i = indice === null ? 0 : indice;
      if (e.key === 'ArrowUp') { i = Math.max(0, i - 1); }
      else if (e.key === 'ArrowDown') { i = Math.min(d.lignes.length - 1, i + 1); }
      else if (e.key === 'Home') { i = 0; }
      else if (e.key === 'End') { i = d.lignes.length - 1; }
      else if (e.key === 'Escape') { cacher(); return; }
      else { return; }
      e.preventDefault();
      montrer(i);
    });
    zone.addEventListener('focus', function () { if (indice === null && geo) { montrer(0); } });
    zone.addEventListener('blur', cacher);
    dessiner();
    ecouterTaille(dessiner);
  }

  function demarrer() {
    Array.prototype.forEach.call(document.querySelectorAll('[data-graphe="evolution"]'), evolution);
    Array.prototype.forEach.call(document.querySelectorAll('[data-graphe="comparaison"]'), comparaison);
  }
  if (document.readyState === 'loading') { document.addEventListener('DOMContentLoaded', demarrer); }
  else { demarrer(); }
})();
"""

SERVICE_WORKER = """
// BudgetBot - service worker.
// Presentation (style, script, icones, page hors ligne) : en cache, toujours.
// Pages contenant des chiffres : JAMAIS en cache, sauf si la copie hors ligne
// est activee (Reglages > Sur ton telephone). Le serveur le dit page par page
// avec l'en-tete X-BudgetBot-Copie :
//   oui    -> page de consultation a garder (tableau de bord, categorie, bilan,
//             comparaison)
//   non    -> page a ne pas garder (import, validation, reglages...)
//   purger -> copie desactivee : tout effacer de cet appareil
const VERSION = 'budgetbot-__VERSION__';
const DONNEES = 'budgetbot-donnees';
const MAX_COPIES = 30;
const COQUILLE = ['/style.css', '/script.js', '/manifest.webmanifest',
                  '/icone-192.png', '/icone-180.png', '/hors-ligne'];

self.addEventListener('install', function (e) {
  e.waitUntil(caches.open(VERSION)
    .then(function (c) { return c.addAll(COQUILLE); })
    .then(function () { return self.skipWaiting(); }));
});

self.addEventListener('activate', function (e) {
  // La copie hors ligne survit aux mises a jour de BudgetBot ; la presentation non.
  e.waitUntil(caches.keys()
    .then(function (cles) {
      return Promise.all(cles.filter(function (k) { return k !== VERSION && k !== DONNEES; })
                             .map(function (k) { return caches.delete(k); }));
    })
    .then(function () { return self.clients.claim(); }));
});

self.addEventListener('fetch', function (e) {
  var req = e.request;
  if (req.method !== 'GET') return;
  var url = new URL(req.url);
  if (url.origin !== self.location.origin) return;

  if (req.mode === 'navigate') {
    e.respondWith(naviguer(e, req));
    return;
  }
  if (COQUILLE.indexOf(url.pathname) !== -1) {
    // Presentation : reseau d'abord (toujours a jour), cache en secours.
    e.respondWith(fetch(req).then(function (r) {
      var copie = r.clone();
      caches.open(VERSION).then(function (c) { c.put(req, copie); });
      return r;
    }).catch(function () { return caches.match(req); }));
  }
  // Tout le reste (telechargements...) : reseau uniquement, jamais de cache.
});

function prolonger(e, promesse) {
  try { e.waitUntil(promesse); } catch (err) { /* la promesse s'execute quand meme */ }
}

async function naviguer(e, req) {
  var rep;
  try {
    rep = await fetch(req);
  } catch (err) {
    return horsLigne(req);
  }
  var politique = rep.headers.get('X-BudgetBot-Copie');
  if (politique === 'purger') {
    prolonger(e, caches.delete(DONNEES));
  } else if (politique === 'oui' && rep.status === 200) {
    prolonger(e, garder(req.url, rep.clone()));
  }
  return rep;
}

async function garder(url, rep) {
  var corps = await rep.arrayBuffer();
  var entetes = new Headers({
    'Content-Type': rep.headers.get('Content-Type') || 'text/html; charset=utf-8',
    'X-Copie-Le': new Date().toISOString()
  });
  var cache = await caches.open(DONNEES);
  await cache.delete(url);
  await cache.put(url, new Response(corps, { status: 200, headers: entetes }));
  var cles = await cache.keys();
  for (var i = 0; i < cles.length - MAX_COPIES; i++) {
    await cache.delete(cles[i]);
  }
}

function quand(iso) {
  var d = new Date(iso);
  if (isNaN(d.getTime())) return 'date inconnue';
  return d.toLocaleString('fr-FR', { weekday: 'long', day: 'numeric', month: 'long',
                                    hour: '2-digit', minute: '2-digit' });
}

async function horsLigne(req) {
  var cache = await caches.open(DONNEES);
  var copie = await cache.match(req.url);
  if (copie) {
    var html = await copie.text();
    var bandeau = `<div class="banniere" style="border-left-color:var(--warn)">`
      + `<strong>Copie hors ligne du ${quand(copie.headers.get('X-Copie-Le'))}.</strong> `
      + `Ton ordinateur est éteint ou injoignable : tu vois les chiffres tels qu'ils `
      + `étaient à ce moment-là. Import, validation et réglages reviendront quand il `
      + `sera rallumé. <button type="button" class="bouton secondaire" `
      + `onclick="location.reload()" style="margin-left:8px">Réessayer</button></div>`
      + `<style>main form { pointer-events: none; opacity: .45; }</style>`;
    return new Response(html.replace('<!--hors-ligne-->', bandeau),
                        { headers: { 'Content-Type': 'text/html; charset=utf-8' } });
  }
  return pageHorsLigne(cache);
}

async function pageHorsLigne(cache) {
  var base = await caches.match('/hors-ligne');
  var html = base ? await base.text()
                  : '<!doctype html><meta charset="utf-8"><h1>BudgetBot est injoignable</h1><!--copies-->';
  var lignes = [];
  var cles = await cache.keys();
  for (var i = cles.length - 1; i >= 0; i--) {
    var u = new URL(cles[i].url);
    if (u.pathname.endsWith('/contenu')) continue;   // contenu d'un bilan, pas une page
    var rep = await cache.match(cles[i]);
    if (!rep) continue;
    var texte = await rep.text();
    var debut = texte.indexOf('<title>'), fin = texte.indexOf('</title>');
    var titre = (debut >= 0 && fin > debut) ? texte.slice(debut + 7, fin) : 'Page';
    titre = titre.replace('BudgetBot — ', '');
    var lien = (u.pathname + u.search).split('"').join('%22');
    lignes.push(`<li><a href="${lien}">${titre}</a><br>`
                + `<small>copie du ${quand(rep.headers.get('X-Copie-Le'))}</small></li>`);
  }
  if (lignes.length) {
    html = html.replace('<!--copies-->',
      `<h2>Consultable hors ligne</h2><ul class="copies">${lignes.join('')}</ul>`);
  }
  return new Response(html, { headers: { 'Content-Type': 'text/html; charset=utf-8' } });
}
"""

PAGE_HORS_LIGNE = """<!doctype html>
<html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>BudgetBot injoignable</title>
<style>
  :root { color-scheme: light dark; }
  body { margin: 0; min-height: 100vh; display: grid; place-items: center;
         font: 16px/1.5 system-ui, -apple-system, sans-serif;
         background: #f9f9f7; color: #0b0b0b; padding: 24px; box-sizing: border-box; }
  @media (prefers-color-scheme: dark) { body { background: #0d0d0d; color: #fff; } }
  main { max-width: 420px; }
  h1 { font-size: 20px; margin: 0 0 12px; }
  li { margin: 6px 0; color: #898781; }
  button { font: inherit; font-weight: 600; margin-top: 18px; padding: 10px 20px;
           border-radius: 10px; border: 0; background: #2a78d6; color: #fff; }
  h2 { font-size: 17px; margin: 28px 0 8px; }
  ul.copies { list-style: none; padding: 0; margin: 0; }
  ul.copies li { margin: 0 0 12px; color: inherit; }
  ul.copies a { color: #2a78d6; font-weight: 600; text-decoration: none; }
  ul.copies small { color: #898781; }
</style></head>
<body><main>
<h1>BudgetBot est injoignable</h1>
<p>Vérifie que :</p>
<ul>
  <li>l'ordinateur est allumé et BudgetBot ouvert ;</li>
  <li>Tailscale est connecté sur ce téléphone.</li>
</ul>
<button onclick="location.reload()">Réessayer</button>
<!--copies-->
</main></body></html>
"""

GABARIT = """<!doctype html>
<html lang="fr"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>BudgetBot — {{ titre }}</title>
<link rel="stylesheet" href="{{ url_for('style') }}">
<link rel="icon" href="{{ url_for('favicon') }}" type="image/svg+xml">
<link rel="manifest" href="{{ url_for('manifeste') }}">
<link rel="apple-touch-icon" href="{{ url_for('icone_png', taille=180) }}">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="BudgetBot">
<meta name="apple-mobile-web-app-status-bar-style" content="default">
<meta name="theme-color" content="#fcfcfb" media="(prefers-color-scheme: light)">
<meta name="theme-color" content="#1a1a19" media="(prefers-color-scheme: dark)">
</head><body>
<header>
  <div class="marque">BudgetBot</div>
  <nav>
    <a href="{{ url_for('tableau_bord') }}" class="{{ 'actif' if page=='accueil' }}">Tableau de bord</a>
    <a href="{{ url_for('valider') }}" class="{{ 'actif' if page=='valider' }}">Validation{% if en_attente %} ({{ en_attente }}){% endif %}</a>
    <a href="{{ url_for('rapport_defaut') }}" class="{{ 'actif' if page=='rapport' }}">Bilan</a>
    <a href="{{ url_for('comparer') }}" class="{{ 'actif' if page=='comparer' }}">Comparer</a>
    <a href="{{ url_for('regles') }}" class="{{ 'actif' if page=='regles' }}">Règles apprises</a>
    <a href="{{ url_for('importer') }}" class="{{ 'actif' if page=='importer' }}">Importer</a>
    <a href="{{ url_for('page_reglages') }}" class="{{ 'actif' if page=='reglages' }}">Réglages</a>
  </nav>
</header>
<main>
<!--hors-ligne-->
{{ corps|safe }}
</main>
<script src="{{ url_for('script') }}"></script>
</body></html>
"""


# Pages de consultation que le telephone peut garder, si la copie hors ligne
# est activee. Ni import, ni validation, ni reglages : rien qui modifie.
PAGES_COPIABLES = {"tableau_bord", "categorie_detail", "rapport_mois", "rapport_contenu",
                   "comparer"}


def _sources_du_rapport(config: Config) -> list[Path]:
    """Fichiers dont une modification doit invalider un rapport en cache.

    Les fichiers de configuration REELLEMENT charges (y compris via --config),
    pas un dossier suppose : sinon modifier la config utilisee ne rafraichirait
    jamais le bilan.
    """
    paquet = Path(__file__).resolve().parent
    sources = list(paquet.glob("*.py"))
    sources += [config.chemin_config, config.chemin_regles]
    if config.chemin_perso:
        sources.append(config.chemin_perso)
    return [f for f in sources if f and f.exists()]


def creer_app(config: Config, chemin_db: Path | None = None) -> Flask:
    app = Flask(__name__)
    app.config["CHEMIN_DB"] = chemin_db
    # Releves et sauvegardes (plusieurs annees d'operations, releves compris).
    app.config["MAX_CONTENT_LENGTH"] = 200 * 1024 * 1024   # 200 Mo

    # Dossier de depot de CETTE base : jamais celui d'un autre profil.
    depot = dossier_imports(chemin_db)

    def _affiche(chemin: Path) -> str:
        try:
            return chemin.resolve().relative_to(RACINE).as_posix() + "/"
        except ValueError:
            return str(chemin)

    depot_affiche = _affiche(depot).rstrip("/")
    rapports_affiche = _affiche(dossier_rapports(chemin_db))

    def conn():
        return stockage.connexion(app.config["CHEMIN_DB"])

    @app.before_request
    def _controle_acces_distant():
        """Port reserve a tailscale serve : identite Tailscale obligatoire.

        Distinguer par le PORT et non par l'adresse : tailscale serve se connecte
        lui aussi depuis 127.0.0.1. Seul le port dit si la requete vient du
        tailnet. Et sur ce port, l'en-tete Tailscale-User-Login est pose par
        serve lui-meme (qui supprime toute copie envoyee par le client) : il est
        fiable. Un appareil tagge n'en recoit pas -> refuse.
        """
        port_distant = app.config.get("PORT_DISTANT")
        if not port_distant or request.environ.get("SERVER_PORT") != str(port_distant):
            return None

        acces = config.acces_distant
        login = (request.headers.get("Tailscale-User-Login") or "").strip()
        autorises = [str(u).strip().lower()
                     for u in (acces.get("utilisateurs_autorises") or []) if u]
        if (acces.get("actif") and login
                and (not autorises or login.lower() in autorises)):
            return None

        raison = ("accès distant désactivé dans la configuration"
                  if not acces.get("actif") else
                  "aucune identité Tailscale (appareil taggé ou requête hors "
                  "tailscale serve)" if not login else
                  "utilisateur non autorisé")
        return Response(
            "<!doctype html><meta charset='utf-8'><meta name='viewport' "
            "content='width=device-width,initial-scale=1'><title>Accès refusé</title>"
            "<body style='font:16px system-ui;padding:40px 24px;max-width:520px;"
            "margin:auto'><h1 style='font-size:20px'>Accès refusé</h1>"
            f"<p>{html.escape(raison)}.</p></body>",
            status=403, mimetype="text/html")

    @app.before_request
    def _refuser_envoi_externe():
        """Une page piegee ouverte dans le meme navigateur pourrait envoyer un
        formulaire a BudgetBot (supprimer une categorie, changer un budget...) :
        sans compte ni cookie, rien d'autre ne l'arreterait. Sec-Fetch-Site est
        pose par le navigateur lui-meme, la page ne peut pas le falsifier. Absent
        (ligne de commande, tres vieux navigateur) : accepte."""
        if request.method in ("GET", "HEAD", "OPTIONS"):
            return None
        provenance = request.headers.get("Sec-Fetch-Site", "")
        if provenance and provenance not in ("same-origin", "none"):
            return Response("Envoi refusé : il ne vient pas d'une page de BudgetBot.",
                            status=403, mimetype="text/plain")
        return None

    @app.after_request
    def _entetes(reponse):
        # Les pages contiennent tes chiffres : ni cache HTTP, ni instantane
        # conserve par le navigateur de l'iPhone.
        if reponse.mimetype == "text/html":
            reponse.headers["Cache-Control"] = "no-store"
            # Ce que le telephone peut garder (voir SERVICE_WORKER).
            if not config.copie_hors_ligne:
                politique = "purger"
            elif (request.method == "GET" and reponse.status_code == 200
                  and request.endpoint in PAGES_COPIABLES):
                politique = "oui"
            else:
                politique = "non"
            reponse.headers["X-BudgetBot-Copie"] = politique
        reponse.headers.setdefault("X-Content-Type-Options", "nosniff")
        reponse.headers.setdefault("Referrer-Policy", "no-referrer")
        reponse.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        return reponse

    @app.before_request
    def _config_a_jour():
        # Un budget modifie (interface ou config.yaml a la main) doit se voir
        # tout de suite, sans redemarrer BudgetBot.
        config.recharger_si_modifie()

    def page(titre: str, corps: str, nom_page: str, en_attente: int = 0) -> str:
        if config.erreur_rechargement:
            corps = (
                "<div class='banniere' style='border-left-color:var(--crit)'>"
                "<strong>Configuration invalide, modifications ignorées.</strong> "
                "BudgetBot continue avec la dernière configuration valide.<br>"
                f"<code>{html.escape(config.erreur_rechargement)}</code></div>" + corps)
        return render_template_string(GABARIT, titre=titre, corps=corps,
                                      page=nom_page, en_attente=en_attente)

    # -- ressources statiques servies en local -----------------------------
    @app.route("/style.css")
    def style():
        return Response(FEUILLE_STYLE, mimetype="text/css")

    @app.route("/script.js")
    def script():
        return Response(SCRIPT, mimetype="application/javascript")

    @app.route("/manifest.webmanifest")
    def manifeste():
        manifeste = {
            "id": "/", "name": "BudgetBot", "short_name": "BudgetBot",
            "description": "Budget et catégorisation des dépenses, 100 % local",
            "lang": "fr", "start_url": "/", "scope": "/", "display": "standalone",
            "background_color": "#f9f9f7", "theme_color": "#2a78d6",
            "icons": [
                {"src": url_for("icone_png", taille=192), "sizes": "192x192",
                 "type": "image/png"},
                {"src": url_for("icone_png", taille=512), "sizes": "512x512",
                 "type": "image/png"},
                {"src": url_for("icone_maskable"), "sizes": "512x512",
                 "type": "image/png", "purpose": "maskable"},
            ],
        }
        return Response(json.dumps(manifeste, ensure_ascii=False),
                        mimetype="application/manifest+json")

    @app.route("/icone-<int:taille>.png")
    def icone_png(taille: int):
        if taille not in (180, 192, 512):
            abort(404)
        # 180 = icone d'ecran d'accueil iOS : fond plein, iOS arrondit lui-meme.
        return Response(icone.png(taille, pleine=(taille == 180)), mimetype="image/png")

    @app.route("/icone-maskable-512.png")
    def icone_maskable():
        return Response(icone.png(512, pleine=True), mimetype="image/png")

    @app.route("/hors-ligne")
    def hors_ligne():
        return Response(PAGE_HORS_LIGNE, mimetype="text/html")

    @app.route("/sw.js")
    def service_worker():
        # Version derivee du contenu : une mise a jour de BudgetBot invalide
        # automatiquement l'ancien cache sur l'iPhone.
        version = hashlib.sha1((FEUILLE_STYLE + SCRIPT + SERVICE_WORKER + PAGE_HORS_LIGNE)
                               .encode()).hexdigest()[:10]
        reponse = Response(SERVICE_WORKER.replace("__VERSION__", version),
                           mimetype="application/javascript")
        reponse.headers["Cache-Control"] = "no-cache"
        return reponse

    @app.route("/favicon.ico")
    def favicon():
        # SVG genere ici meme : aucune ressource distante, aucun fichier binaire.
        svg = ("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'>"
               "<rect width='32' height='32' rx='7' fill='#2a78d6'/>"
               "<rect x='7' y='17' width='4.5' height='8' rx='1.2' fill='#fff'/>"
               "<rect x='13.7' y='12' width='4.5' height='13' rx='1.2' fill='#fff'/>"
               "<rect x='20.4' y='7' width='4.5' height='18' rx='1.2' fill='#fff'/>"
               "</svg>")
        return Response(svg, mimetype="image/svg+xml")

    # -- periodes ----------------------------------------------------------
    def _code_demande(c, *noms) -> str:
        """Code de periode lu dans l'URL, sinon le mois le plus recent."""
        for nom in noms:
            code = request.args.get(nom) or ""
            if mod_budget.code_periode_valide(code):
                return code
        disponibles = stockage.mois_disponibles(c)
        return disponibles[0] if disponibles else mod_budget.mois_courant()

    def _json_sur(donnees) -> str:
        """JSON pour un <script type="application/json"> : un libelle de categorie
        (saisi dans les Reglages) ne peut ni fermer la balise, ni injecter du HTML."""
        texte_json = json.dumps(donnees, ensure_ascii=False, allow_nan=False)
        return (texte_json.replace("&", "\\u0026").replace("<", "\\u003c")
                .replace(">", "\\u003e"))

    def _bloc_evolution(c, periode) -> str:
        """Courbes mois par mois, une categorie en couleur, tableau des valeurs exactes."""
        donnees = mod_budget.evolution_mensuelle(c, config, periode)
        if not donnees["series"]:
            return ""
        esc = html.escape
        en_cours = donnees.get("en_cours") or {}
        entete = "".join(
            f"<th class='n'>{esc(e)}"
            + (f" (au {en_cours['jour']})" if m == en_cours.get("mois") else "") + "</th>"
            for m, e in zip(donnees["mois"], donnees["etiquettes"]))
        rangs = []
        for serie in donnees["series"]:
            cellules = "".join(
                "<td class='n'>—</td>" if v is None
                else f"<td class='n'>{esc(mod_budget.texte_signe(-v + 0.0, ''))}</td>"
                for v in serie["valeurs"])
            rangs.append(
                f"<tr><th scope='row'><span class='puce' style='background:"
                f"{esc(serie['couleur'])}'></span>{esc(serie['libelle'])}</th>{cellules}</tr>")
        return (
            "<h2>Évolution par mois</h2>"
            f"<div class='carte' data-graphe='evolution' data-devise='{esc(config.devise)}'>"
            "<div class='graphe-titre'></div>"
            "<div class='meta' style='margin:0 0 6px'>Touche ou survole le graphique pour "
            "lire chaque mois (au clavier : flèches). Catégorie en couleur :</div>"
            "<div class='choix-series' role='group' aria-label='Catégorie mise en avant'></div>"
            "<div class='graphe' tabindex='0' aria-label='Graphique : argent sorti par mois'></div>"
            f"<script type='application/json' class='donnees-graphe'>{_json_sur(donnees)}</script>"
            "<details class='valeurs-exactes'><summary>Valeurs exactes, mois par mois "
            f"({esc(config.devise)}, − = sorti)</summary>"
            "<div class='defile-x'><table><thead><tr><th>Catégorie</th>" + entete
            + "</tr></thead><tbody>" + "".join(rangs) + "</tbody></table></div></details>"
            "</div>")

    def _selecteur_periode(c, actuel: str, lien) -> str:
        """Pastilles : depuis le debut / annees, puis les mois de l'annee en cours."""
        mois = mod_budget.mois_avec_donnees(c)
        if not mois:
            return ""
        annees = mod_budget.annees_avec_donnees(c)
        annee_affichee = actuel[:4] if actuel != "tout" else annees[0]

        def pastille(code, texte_lien):
            classe = " class='actif'" if code == actuel else ""
            return f"<a href='{lien(code)}'{classe}>{html.escape(texte_lien)}</a>"

        rang_haut = [pastille("tout", "Depuis le début")]
        rang_haut += [pastille(a, a) for a in annees]
        rang_mois = [pastille(m, mod_rapport.MOIS_COURT[int(m[5:7]) - 1])
                     for m in mois if m.startswith(annee_affichee)]
        return ("<div class='periodes'>"
                "<div class='rang'><span class='titre-rang'>Période</span>"
                + "".join(rang_haut) + "</div>"
                f"<div class='rang'><span class='titre-rang'>{annee_affichee}</span>"
                + "".join(rang_mois) + "</div></div>")

    # -- tableau de bord ---------------------------------------------------
    @app.route("/")
    def tableau_bord():
        c = conn()
        try:
            code = _code_demande(c, "periode", "mois")
            periode = mod_budget.construire_periode(c, code)
            synthese = mod_budget.analyser_periode(c, config, periode)
            flux_categories = mod_budget.depenses_par_categorie_multi(c, periode.mois)
            attente = stockage.nb_a_valider(c)
            stats = stockage.statistiques(c)
            selecteur = _selecteur_periode(
                c, code, lambda p: url_for("tableau_bord", periode=p))
            bloc_evolution = _bloc_evolution(c, periode)
            precedent = (mod_budget.periode_precedente_avec_donnees(c, code)
                         if periode.nature in ("mois", "annee") else None)
            impossibles = stockage.operations_date_impossible(c)
            non_comptees = stockage.non_comptees_par_categorie(c, periode.mois)
        finally:
            c.close()

        d = config.devise
        titre = synthese.libelle[:1].upper() + synthese.libelle[1:]
        parties = [f"<h1>{html.escape(titre)}</h1>", selecteur]
        if precedent:
            parties.append(
                f"<div class='meta' style='margin:-4px 0 14px'><a href='"
                f"{url_for('comparer', a=precedent, b=code)}'>⇄ Comparer avec "
                f"{html.escape(mod_budget.libelle_periode_courte(precedent).lower())}</a>"
                "</div>")
        if synthese.nb_mois > 1:
            parties.append(
                f"<div class='meta'>{synthese.nb_mois} mois couverts par tes données · "
                f"budget de la période = somme des budgets de chacun de ces "
                f"{synthese.nb_mois} mois</div>")

        if impossibles:
            exemples = " · ".join(
                f"{r['date_op']} {r['libelle'][:40]} {mod_budget.texte_signe(r['montant'], d)}"
                for r in impossibles[:3]) + (" …" if len(impossibles) > 3 else "")
            confirmation = ("Supprimer ces opérations ? Si l'une d'elles compte, corrige sa "
                            "date dans le relevé, puis réimporte-le.")
            parties.append(
                "<div class='banniere' style='border-left-color:var(--crit)'>"
                f"<strong>{len(impossibles)} opération(s) avec une date impossible</strong> "
                f"({html.escape(exemples)}) : elles ne comptent dans aucune période. Elles "
                "viennent d'un relevé importé par une ancienne version de BudgetBot. "
                f"<form method='post' action='{url_for('supprimer_dates_impossibles')}' "
                "style='display:inline'><button class='bouton danger' type='submit' "
                "style='padding:3px 10px;font-size:12px' "
                f"data-confirm='{html.escape(confirmation)}' "
                "onclick='return confirm(this.dataset.confirm)'>Les supprimer</button>"
                "</form></div>")

        if attente:
            parties.append(
                f"<div class='banniere'><strong>{attente} opération(s) à valider.</strong> "
                f"Les totaux ci-dessous les incluent mais ne sont pas définitifs. "
                f"<a href='{url_for('valider')}'>Passer à la validation →</a></div>")
        else:
            parties.append(
                "<div class='banniere ok'>Tout est validé. Les chiffres sont définitifs.</div>")

        def signe(valeur: float) -> str:
            return ("+" if valeur > 0 else "") + mod_budget.formater_montant(valeur, d)

        def tuile(titre: str, valeur: str, cle_lien: str | None = None,
                  sous: str | None = None) -> str:
            contenu = (f"<div class='k'>{html.escape(titre)}</div>"
                       f"<div class='v'>{html.escape(valeur)}</div>"
                       + (f"<div class='s'>{html.escape(sous)}</div>" if sous else ""))
            if cle_lien:
                lien = url_for("categorie_detail", cle=cle_lien, periode=code)
                return f"<a class='tuile lien' href='{lien}'>{contenu}</a>"
            return f"<div class='tuile'>{contenu}</div>"

        cle_revenus = next((k for k in config.categories
                            if config.type_categorie(k) == "revenu"), None)
        cle_epargne = next((k for k in config.categories
                            if config.type_categorie(k) == "epargne"), None)
        ep = synthese.apport_epargne
        gains = synthese.gains_epargne
        parties.append("<div class='tuiles'>" + "".join([
            tuile("Revenus", mod_budget.texte_signe(synthese.total_revenus, d), cle_revenus,
                  sous=(f"dont {signe(gains)} gagnés sur ton épargne" if gains else None)),
            tuile("Dépenses", mod_budget.texte_signe(-synthese.total_depenses, d),
                  sous="clique une catégorie pour le détail"),
            tuile("Excédent" if synthese.solde >= 0 else "Déficit", signe(synthese.solde),
                  sous="revenus + dépenses"),
            tuile("Épargne", signe(ep), cle_epargne,
                  sous=("capital repris, hors excédent" if ep > 0 else
                        "placée, hors excédent" if ep < 0 else None)),
            tuile("Opérations", str(synthese.nb_transactions)),
        ]) + "</div>")

        # Une categorie « revenu » remplie de sorties d'argent fait baisser les
        # revenus : erreur de type presque certaine, a signaler en clair.
        for cle_neg, sorti in synthese.revenus_negatifs:
            nom = html.escape(config.libelle_categorie(cle_neg))
            parties.append(
                "<div class='banniere' style='border-left-color:var(--crit);margin-top:12px'>"
                f"<strong>« {nom} » fait baisser tes revenus de "
                f"{html.escape(mod_budget.formater_montant(sorti, d))}.</strong> "
                f"Cette catégorie est de type <em>Revenu</em> mais contient surtout des "
                f"sorties d'argent. Dans <a href='{url_for('page_reglages')}'>Réglages</a>, "
                f"choisis plutôt <em>Virement interne</em> (vers tes propres comptes, hors "
                f"totaux) ou <em>Dépense</em> (argent donné ou payé). "
                f"<a href='{url_for('categorie_detail', cle=cle_neg, periode=code)}'>"
                f"Voir ses opérations</a></div>")

        # Rapprochement : relie les totaux a l'argent reellement entre et sorti.
        # Le non classe est compte (sorties en depenses, entrees en revenus) : il
        # ne fait plus partie de l'ecart, on dit seulement qu'il attend.
        ecarts = []
        if abs(ep) >= 0.01:
            texte_ep = html.escape(("épargne placée " if ep < 0 else "capital d'épargne repris ")
                                   + signe(ep))
            ecarts.append(
                f"<a href='{url_for('categorie_detail', cle=cle_epargne, periode=code)}'>"
                f"{texte_ep}</a>" if cle_epargne else texte_ep)
        cle_virements = config.virements_internes.get("categorie")
        if abs(synthese.net_virements_internes) >= 0.01 and cle_virements in config.categories:
            ecarts.append(
                f"<a href='{url_for('categorie_detail', cle=cle_virements, periode=code)}'>"
                f"virements internes sans contrepartie "
                f"{html.escape(signe(synthese.net_virements_internes))}</a>")
        parties.append(
            "<div class='meta' style='margin:10px 0 0'>"
            f"Argent réellement entré − sorti sur tes comptes importés : "
            f"<strong>{html.escape(signe(synthese.flux_reel))}</strong>."
            + (" Écart avec l'excédent : " + " · ".join(ecarts)
               + ", hors de l'excédent." if ecarts else "")
            + " Ce n'est pas le solde bancaire : BudgetBot ne voit que les opérations "
              "importées.</div>")
        if synthese.nb_a_classer:
            parties.append(
                "<div class='meta' style='margin:6px 0 0'>"
                f"<a href='{url_for('categorie_detail', cle=CATEGORIE_DEFAUT, periode=code)}'>"
                f"{synthese.nb_a_classer} opération(s) à classer</a> "
                f"({html.escape(signe(synthese.net_a_classer))}) : déjà comptée(s), les "
                "sorties dans les dépenses et les entrées dans les revenus. Classe-les pour "
                "qu'elles rejoignent leur catégorie et son budget.</div>")
        if non_comptees:
            liens = " · ".join(
                f"<a href='{url_for('categorie_detail', cle=k, periode=code)}'>"
                f"{html.escape(config.libelle_categorie(k))} ({v['nb']})</a>"
                for k, v in sorted(non_comptees.items(),
                                   key=lambda kv: config.libelle_categorie(kv[0])))
            parties.append(
                "<div class='meta' style='margin:6px 0 0'>"
                f"{synthese.nb_non_comptees} opération(s) non comptée(s) sur la période "
                f"({html.escape(signe(synthese.net_non_comptees))}), affichées mais exclues "
                f"de tous les chiffres : {liens}.</div>")

        # Alertes
        alertes = synthese.alertes()
        parties.append("<h2>Alertes budgétaires</h2>")
        if not alertes:
            parties.append("<div class='carte'>Aucune catégorie en dérive.</div>")
        else:
            for l in alertes:
                mention = mod_budget.mention(l)
                classe = "b-alerte" if l.statut == STATUT_ALERTE else "b-warning"
                proj = ""
                if (not l.est_objectif and l.ratio_projection
                        and l.ratio_projection >= 1.0):
                    proj = (f" · projection fin de mois "
                            f"{mod_rapport._fmt(l.projection, d)} "
                            f"({l.ratio_projection:.0%})")
                parties.append(
                    f"<div class='carte'>"
                    f"<span class='badge {classe}'>{html.escape(mention)}</span> "
                    f"<strong> <a class='lien-cat' href='"
                    f"{url_for('categorie_detail', cle=l.categorie, periode=code)}'>"
                    f"{html.escape(l.libelle)}</a></strong> — "
                    f"{html.escape(mod_budget.texte_progression(l, d))} "
                    f"({l.ratio:.0%}){proj}</div>")

        # Detail
        col_comp = periode.libelle_comparaison
        parties.append("<h2>Par catégorie</h2><div class='carte'><table>"
                       "<thead><tr><th>Catégorie</th><th class='n'>Réalisé</th>"
                       "<th class='n'>Budget</th><th>Progression</th>"
                       + (f"<th class='n'>{html.escape(col_comp)}</th>" if col_comp else "")
                       + f"<th class='n'>{html.escape(periode.libelle_moyenne)}</th>"
                       "<th class='n'>Lignes</th></tr></thead><tbody>")
        for l in synthese.lignes_triees():
            if l.budget:
                couleur = mod_rapport.couleur_statut(l.statut)
                largeur = max(0, min(100, (l.ratio or 0) * 100))
                jauge = (f"<div class='jauge'><span style='width:{largeur:.0f}%;"
                         f"background:{couleur}'></span></div>"
                         f"<span class='badge b-{l.statut}' style='margin-top:4px;"
                         f"display:inline-block'>{l.ratio:.0%} · "
                         f"{mod_budget.mention_detaillee(l)}</span>")
            else:
                jauge = "<span class='badge'>pas de budget</span>"
            parties.append(
                f"<tr><td><a class='lien-cat' href='"
                f"{url_for('categorie_detail', cle=l.categorie, periode=code)}'>"
                f"<span class='puce' style='background:"
                f"{html.escape(config.couleur(l.categorie))}'></span>"
                f"{html.escape(l.libelle)}</a></td>"
                f"<td class='n'>{mod_budget.texte_realise(l, d)}</td>"
                f"<td class='n'>{mod_rapport._fmt(l.budget, d) if l.budget else '—'}"
                + (f"<div class='meta' style='margin:2px 0 0' title='Budget fixé pour "
                   f"{l.couverture[0]} des {l.couverture[1]} mois : la progression ne "
                   f"compte que la dépense de ces mois-là.'>sur {l.couverture[0]} mois "
                   f"/ {l.couverture[1]}</div>" if l.couverture else "")
                + "</td>"
                f"<td>{jauge}</td>"
                + (f"<td class='n'>"
                   f"{mod_budget.texte_signe(mod_budget.signe_bancaire(l.mois_precedent), d)}</td>"
                   if col_comp else "")
                + f"<td class='n'>"
                f"{mod_budget.texte_signe(mod_budget.signe_bancaire(l.moyenne_3_mois), d)}</td>"
                f"<td class='n'>{l.nb_transactions}</td></tr>")
        parties.append("</tbody></table></div>")
        parties.append(bloc_evolution)

        # Revenus et virements internes n'ont pas de ligne de budget : sans cette
        # section, leurs operations etaient introuvables depuis le tableau de bord.
        roles = {"revenu": "compte dans les revenus",
                 "transfert": "exclu des totaux"}
        hors_budget = [
            (cle, flux_categories[cle]) for cle in config.categories_selectionnables()
            if config.type_categorie(cle) in roles and flux_categories.get(cle, {}).get("nb")]
        if hors_budget:
            parties.append("<h2>Revenus et virements</h2><div class='carte'><table>"
                           "<thead><tr><th>Catégorie</th><th class='n'>Net</th>"
                           "<th>Rôle</th><th class='n'>Lignes</th></tr></thead><tbody>")
            for cle, flux in hors_budget:
                net = -flux["realise"]
                parties.append(
                    f"<tr><td><a class='lien-cat' href='"
                    f"{url_for('categorie_detail', cle=cle, periode=code)}'>"
                    f"<span class='puce' style='background:"
                    f"{html.escape(config.couleur(cle))}'></span>"
                    f"{html.escape(config.libelle_categorie(cle))}</a></td>"
                    f"<td class='n {'positif' if net > 0 else 'negatif' if net < 0 else ''}'>"
                    f"{'+' if net > 0 else ''}{mod_budget.formater_montant(net, d)}</td>"
                    f"<td><span class='badge'>{roles[config.type_categorie(cle)]}</span></td>"
                    f"<td class='n'>{flux['nb']}</td></tr>")
            parties.append("</tbody></table></div>")

        parties.append(
            f"<h2>Rapport</h2><div class='carte'>"
            f"<a class='bouton' href='{url_for('rapport_mois', mois=code)}' "
            f"style='text-decoration:none'>Voir le bilan complet — "
            f"{html.escape(synthese.libelle)}</a>"
            f"<div class='meta' style='margin:12px 0 0'>Base : "
            f"{stats['transactions']} opérations · {stats['regles_apprises']} "
            f"règles apprises · {stats['corrections']} corrections enregistrées</div>"
            f"</div>")

        return page(titre, "".join(parties),
                    "accueil", attente)

    # -- comparer deux periodes ----------------------------------------------
    @app.route("/dates-impossibles/supprimer", methods=["POST"])
    def supprimer_dates_impossibles():
        c = conn()
        try:
            stockage.supprimer_operations_date_impossible(c)
        finally:
            c.close()
        return redirect(url_for("tableau_bord"))

    @app.route("/comparer")
    def comparer():
        c = conn()
        try:
            attente = stockage.nb_a_valider(c)
            mois = stockage.mois_disponibles(c)
            if not mois:
                return redirect(url_for("importer", message="Importe d'abord un relevé."))
            annees = mod_budget.annees_avec_donnees(c)

            def lu(nom):
                code = request.args.get(nom) or ""
                return code if (code != "tout" and mod_budget.code_periode_valide(code)) else None

            code_b = lu("b") or mois[0]
            code_a = lu("a") or (mois[1] if len(mois) > 1 else mois[0])
            donnees = mod_budget.comparer_periodes(c, config, code_a, code_b)
        finally:
            c.close()

        esc = html.escape
        d = config.devise
        la, lb = donnees["a"]["libelle"], donnees["b"]["libelle"]

        def options(choisi):
            codes = list(mois) + list(annees)
            if choisi not in codes:
                codes.insert(0, choisi)
            return "".join(
                f"<option value='{esc(code)}'{' selected' if code == choisi else ''}>"
                f"{esc(mod_budget.libelle_periode_courte(code))}</option>" for code in codes)

        if len(mois) < 2 and len(annees) < 2:
            return page("Comparer", "<h1>Comparer deux périodes</h1>"
                        "<div class='carte'>Une seule période importée pour l'instant : "
                        f"{esc(la)}. Importe un autre relevé pour pouvoir comparer.</div>",
                        "comparer", attente)

        parties = [
            "<h1>Comparer deux périodes</h1>",
            "<form method='get' class='comparer-form'>"
            f"<label>Période A<select name='a'>{options(code_a)}</select></label>"
            "<span style='padding-bottom:8px;color:var(--muted)'>→</span>"
            f"<label>Période B<select name='b'>{options(code_b)}</select></label>"
            "<button class='bouton' type='submit'>Comparer</button>"
            f"<a class='bouton secondaire' style='text-decoration:none' "
            f"href='{url_for('comparer', a=code_b, b=code_a)}'>Inverser</a></form>",
            "<div class='meta'>Montants en signe bancaire : + entré, − sorti. "
            "<strong>Écart = B − A</strong> : positif quand B te laisse plus d'argent "
            "(moins dépensé ou plus reçu).</div>",
        ]
        if donnees["memes_mois"]:
            parties.append(
                "<div class='meta'>Années comparées <strong>à périmètre égal</strong>, "
                "sur les mois présents dans les deux : "
                f"{esc(', '.join(donnees['memes_mois']))}.</div>")
        for cote in ("a", "b"):
            if not donnees[cote]["nb_operations"]:
                parties.append(
                    f"<div class='banniere'>Aucune opération importée pour "
                    f"<strong>{esc(donnees[cote]['libelle'])}</strong> : ses montants à "
                    "0 ne sont pas des dépenses nulles, la comparaison n'a pas de sens."
                    "</div>")
            elif donnees[cote]["en_cours_jusquau"]:
                jour = int(donnees[cote]["en_cours_jusquau"][8:10])
                parties.append(
                    f"<div class='banniere'><strong>{esc(donnees[cote]['libelle'])}</strong>"
                    f" est en cours : opérations jusqu'au {jour} seulement. Les écarts "
                    "avec un mois complet vont encore bouger.</div>")
        if donnees["a"]["nb_mois"] != donnees["b"]["nb_mois"]:
            parties.append(
                "<div class='banniere'>Les deux périodes ne couvrent pas le même nombre "
                f"de mois ({donnees['a']['nb_mois']} et {donnees['b']['nb_mois']}) : "
                "compare plutôt des périodes de même durée.</div>")

        noms = {"revenus": "Revenus", "depenses": "Dépenses", "epargne": "Épargne",
                "excedent": "Excédent"}
        tuiles = []
        for cle, nom in noms.items():
            va, vb = donnees["a"]["totaux"][cle], donnees["b"]["totaux"][cle]
            ecart = donnees["ecarts"][cle]
            tuiles.append(
                f"<div class='tuile'><div class='k'>{esc(nom)}</div>"
                f"<div class='v'>{esc(mod_budget.texte_signe(vb + 0.0, d))}</div>"
                f"<div class='s'>{esc(la)} : {esc(mod_budget.texte_signe(va + 0.0, d))}<br>"
                f"Écart : <strong>{esc(mod_budget.texte_signe(ecart + 0.0, d))}</strong></div>"
                "</div>")
        parties.append("<div class='tuiles'>" + "".join(tuiles) + "</div>")

        if donnees["lignes"]:
            graphe = {"a": {"libelle": la}, "b": {"libelle": lb},
                      "lignes": [{"libelle": l["libelle"], "a": l["a"] + 0.0,
                                  "b": l["b"] + 0.0, "ecart": l["ecart"] + 0.0}
                                 for l in donnees["lignes"]]}
            parties.append(
                "<h2>Par catégorie</h2>"
                f"<div class='carte' data-graphe='comparaison' data-devise='{esc(d)}'>"
                "<div class='legende'>"
                f"<span><span class='rond' style='background:var(--serie-a)'></span>A · {esc(la)}</span>"
                f"<span><span class='rond' style='background:var(--serie-b)'></span>B · {esc(lb)}</span>"
                "</div>"
                "<div class='graphe' tabindex='0' aria-label='Graphique de comparaison'></div>"
                f"<script type='application/json' class='donnees-graphe'>{_json_sur(graphe)}</script>"
                "<div class='meta' style='margin:8px 0 0'>Touche ou survole une ligne pour "
                "lire les deux montants et l'écart (au clavier : flèches).</div></div>")
            rangs = "".join(
                "<tr>"
                f"<td><a class='lien-cat' href='{url_for('categorie_detail', cle=l['cle'], periode=code_b)}'>"
                f"<span class='puce' style='background:{esc(config.couleur(l['cle']))}'></span>"
                f"{esc(l['libelle'])}</a></td>"
                f"<td class='n'>{esc(mod_budget.texte_signe(l['a'] + 0.0, d))}</td>"
                f"<td class='n'>{esc(mod_budget.texte_signe(l['b'] + 0.0, d))}</td>"
                f"<td class='n'><strong>{esc(mod_budget.texte_signe(l['ecart'] + 0.0, d))}</strong></td>"
                "</tr>" for l in donnees["lignes"])
            parties.append(
                "<div class='carte' style='padding:0'><table><thead><tr>"
                f"<th>Catégorie</th><th class='n'>A · {esc(la)}</th>"
                f"<th class='n'>B · {esc(lb)}</th><th class='n'>Écart (B − A)</th>"
                f"</tr></thead><tbody>{rangs}</tbody></table></div>")
        else:
            parties.append("<div class='carte'>Aucune opération sur ces deux périodes.</div>")

        return page(f"Comparer {la} et {lb}", "".join(parties), "comparer", attente)

    # -- validation --------------------------------------------------------
    @app.route("/valider", methods=["GET", "POST"])
    def valider():
        c = conn()
        try:
            if request.method == "POST":
                # « Compter » vaut pour toutes les lignes affichees, cochees pour
                # validation ou non. Lu seulement si le formulaire avait les cases.
                a_compter, a_exclure = [], []
                if request.form.get("comptage") == "1":
                    for uid in request.form.getlist("ligne"):
                        tx = stockage.transaction(c, uid)
                        if tx is None:
                            continue
                        compter = request.form.get(f"compter__{uid}") == "on"
                        if compter and tx["exclue"] == stockage.NON_COMPTEE:
                            a_compter.append(uid)
                        elif not compter and tx["exclue"] == stockage.COMPTEE:
                            a_exclure.append(uid)
                n_exclues = stockage.changer_comptage(c, a_exclure, stockage.NON_COMPTEE)
                n_comptees = stockage.changer_comptage(c, a_compter, stockage.COMPTEE)

                uids = request.form.getlist("valider")
                choix = [{"uid": uid,
                          "categorie": request.form.get(f"cat__{uid}")}
                         for uid in uids]
                resultat = apprentissage.valider_transactions(
                    c, config, choix,
                    propager=request.form.get("propager") == "on")
                apprentissage.reentrainer(c, config)

                message = (f"{resultat.validees} validée(s), "
                           f"{resultat.corrigees} corrigée(s), "
                           f"{resultat.regles_creees} règle(s) apprise(s), "
                           f"{resultat.propagees} propagée(s)"
                           + (f", {n_exclues} non comptée(s)" if n_exclues else "")
                           + (f", {n_comptees} de nouveau comptée(s)" if n_comptees else ""))
                return redirect(url_for("valider", message=message))

            mois = request.args.get("mois") or None
            lignes = stockage.transactions(c, mois=mois, statut="a_valider")
            attente = stockage.nb_a_valider(c)
            disponibles = stockage.mois_disponibles(c)
        finally:
            c.close()

        d = config.devise
        seuil = config.seuil_revue_manuelle
        parties = ["<h1>Validation des catégorisations</h1>",
                   "<div class='meta'>Rien n'est définitif tant que tu n'as pas "
                   "validé. Chaque correction devient une règle apprise, "
                   "appliquée automatiquement aux prochains relevés.</div>"]

        message = request.args.get("message")
        if message:
            parties.append(f"<div class='banniere ok'>{html.escape(message)}</div>")

        if disponibles:
            liens = [f"<a href='{url_for('valider')}'>"
                     + ("<strong>tous les mois</strong>" if not mois else "tous les mois")
                     + "</a>"]
            for m in disponibles[:12]:
                libelle = mod_rapport.libelle_mois(m)
                liens.append(f"<a href='{url_for('valider', mois=m)}'>"
                             + (f"<strong>{libelle}</strong>" if m == mois else libelle)
                             + "</a>")
            parties.append("<div class='meta'>" + " · ".join(liens) + "</div>")

        if not lignes:
            parties.append("<div class='carte'><div class='vide'>"
                           "Aucune opération en attente. "
                           f"<a href='{url_for('importer')}'>Importer un relevé →</a>"
                           "</div></div>")
            return page("Validation", "".join(parties), "valider", attente)

        options_cat = config.categories_selectionnables()

        parties.append("<form method='post'>"
                       # Bouton par defaut (touche Entree) : la validation, jamais
                       # le « Supprimer » d'une ligne.
                       "<button type='submit' hidden tabindex='-1' "
                       "aria-hidden='true'></button>")
        parties.append(
            "<div class='carte' style='display:flex;gap:20px;align-items:center;"
            "flex-wrap:wrap'>"
            "<label class='option'><input type='checkbox' id='propager' "
            "name='propager' checked> Propager aux libellés identiques</label>"
            "<span style='flex:1'></span>"
            "<button type='button' class='bouton secondaire' "
            "onclick=\"cocher('tout')\">Tout cocher</button>"
            "<button type='button' class='bouton secondaire' "
            f"onclick=\"cocher('sures')\">Seulement les lignes sûres (≥ {seuil:.0%})</button>"
            "<button type='button' class='bouton secondaire' "
            "onclick=\"cocher('rien')\">Tout décocher</button>"
            "</div>")

        retour_validation = url_for("valider", mois=mois) if mois else url_for("valider")
        parties.append(
            "<input type='hidden' name='comptage' value='1'>"
            f"<input type='hidden' name='retour' value='{html.escape(retour_validation)}'>"
            "<div class='meta' style='margin:0 0 10px'>Une opération en double, ou qui ne "
            "doit pas entrer dans tes chiffres ? Décoche <strong>Compter</strong> (elle "
            "reste affichée, hors de tous les chiffres) ou <strong>Supprimer</strong>-la "
            "(récupérable dans le détail de sa catégorie).</div>"
            "<div class='carte defile-x' style='padding:0;margin-top:0'>"
            "<table class='cartes-mobile'>"
            "<thead><tr><th style='width:34px'></th><th>Date</th>"
            "<th>Libellé</th><th class='n'>Montant</th>"
            "<th>Catégorie</th><th>Proposé par</th><th>Compter</th><th></th>"
            "</tr></thead><tbody>")

        signature_precedente, alt = None, False
        for t in lignes:
            if t["signature"] != signature_precedente:
                alt = not alt
                signature_precedente = t["signature"]
            classe_ligne = "groupe-alt" if alt else ""

            sur = "1" if (t["confiance"] or 0) >= seuil else "0"
            montant = float(t["montant"])
            classe_montant = "negatif" if montant < 0 else "positif"

            options = "".join(
                f"<option value='{cle}'"
                f"{' selected' if cle == t['categorie'] else ''}>"
                f"{html.escape(config.libelle_categorie(cle))}</option>"
                for cle in options_cat)

            source = t["source"] or "defaut"
            confiance = (f"{t['confiance']:.0%}"
                         if source in ("ml",) else "")
            titre_detail = html.escape(t["detail"] or "")

            compte = t["exclue"] == stockage.COMPTEE
            confirmation = html.escape(
                f"Supprimer « {t['libelle']} » ({mod_budget.formater_montant(montant, d)}) ? "
                f"Elle sort de tous les chiffres et des listes ; tu pourras la restaurer "
                f"dans le détail de sa catégorie.")
            parties.append(
                f"<tr class='{classe_ligne}{'' if compte else ' non-comptee'}'>"
                f"<td class='c-coche'><input class='ligne' type='checkbox' name='valider' "
                f"value='{t['uid']}' data-sur='{sur}' checked>"
                f"<input type='hidden' name='ligne' value='{t['uid']}'></td>"
                f"<td class='c-date' style='white-space:nowrap'>{t['date_op']}</td>"
                f"<td class='libelle c-libelle' title='{html.escape(t['libelle'])}'>"
                f"{html.escape(t['libelle'])}"
                + ("" if compte else "<span class='badge' style='margin-left:6px'>"
                                     "non comptée</span>")
                + "</td>"
                f"<td class='n c-montant {classe_montant}'>"
                f"{mod_budget.formater_montant(montant, d)}</td>"
                f"<td class='c-cat'><select name='cat__{t['uid']}' "
                f"data-sig='{html.escape(t['signature'])}'>"
                f"{options}</select></td>"
                f"<td class='c-source'><span class='badge b-{source}' title='{titre_detail}'>"
                f"{source} {confiance}</span></td>"
                f"<td class='c-compter'><label><input type='checkbox' "
                f"name='compter__{t['uid']}'{' checked' if compte else ''}> Compter</label></td>"
                f"<td class='c-action'><button class='bouton-croix' type='submit' "
                f"formaction='{url_for('supprimer_operation')}' name='operation' "
                f"value='{t['uid']}' data-confirm='{confirmation}' "
                "onclick='return confirm(this.dataset.confirm)'>Supprimer</button></td>"
                f"</tr>")

        parties.append("</tbody></table></div>")
        parties.append(
            "<div class='barre-actions'>"
            "<button class='bouton' type='submit'>Valider la sélection</button>"
            "<span class='meta' id='compteur' style='margin:0'></span>"
            "</div></form>")

        return page("Validation", "".join(parties), "valider", attente)

    # -- regles apprises ---------------------------------------------------
    @app.route("/regles", methods=["GET", "POST"])
    def regles():
        c = conn()
        try:
            if request.method == "POST":
                if request.form.get("action") == "supprimer":
                    stockage.supprimer_regle_apprise(
                        c, int(request.form["id"]))
                elif request.form.get("action") == "ajouter":
                    apprentissage.apprendre_motif(
                        c, config, request.form.get("motif", ""),
                        request.form.get("categorie", ""))
                return redirect(url_for("regles"))

            apprises = stockage.regles_apprises(c)
            attente = stockage.nb_a_valider(c)
        finally:
            c.close()

        parties = ["<h1>Règles apprises</h1>",
                   "<div class='meta'>Ces règles viennent de tes corrections. "
                   "Elles sont prioritaires sur <code>config/rules.yaml</code>. "
                   "Supprime-en une si elle n'est plus juste.</div>"]

        options = "".join(f"<option value='{cle}'>{html.escape(config.libelle_categorie(cle))}"
                          f"</option>" for cle in config.categories_selectionnables())
        parties.append(
            "<div class='carte'><form method='post' style='display:flex;gap:10px;"
            "align-items:center;flex-wrap:wrap'>"
            "<input type='hidden' name='action' value='ajouter'>"
            "<input type='text' name='motif' placeholder='Motif, ex. SNCF' "
            "style='min-width:220px'>"
            f"<select name='categorie'>{options}</select>"
            "<button class='bouton' type='submit'>Ajouter une règle « contient »</button>"
            "<span class='meta' style='margin:0'>S'applique à tout libellé "
            "contenant ce texte.</span>"
            "</form></div>")

        if not apprises:
            parties.append("<div class='carte'><div class='vide'>Aucune règle "
                           "apprise pour l'instant. Corrige des opérations dans "
                           "l'écran de validation et elles apparaîtront ici.</div></div>")
        else:
            parties.append("<div class='carte' style='padding:0'><table><thead><tr>"
                           "<th>Motif</th><th>Type</th><th>Catégorie</th>"
                           "<th class='n'>Utilisations</th><th></th>"
                           "</tr></thead><tbody>")
            for r in apprises:
                parties.append(
                    f"<tr><td class='libelle'>{html.escape(r['motif'])}</td>"
                    f"<td><span class='badge'>{html.escape(r['type_motif'])}</span></td>"
                    f"<td><span class='puce' style='background:"
                    f"{config.couleur(r['categorie'])}'></span>"
                    f"{html.escape(config.libelle_categorie(r['categorie']))}</td>"
                    f"<td class='n'>{r['occurrences']}</td>"
                    f"<td class='n'><form method='post' style='margin:0'>"
                    f"<input type='hidden' name='action' value='supprimer'>"
                    f"<input type='hidden' name='id' value='{r['id']}'>"
                    f"<button class='bouton secondaire' type='submit'>Supprimer"
                    f"</button></form></td></tr>")
            parties.append("</tbody></table></div>")

        return page("Règles apprises", "".join(parties), "regles", attente)


    # -- reglages -------------------------------------------------------------
    @app.route("/mobile")
    def page_mobile():
        """Adresse et code a scanner pour ouvrir BudgetBot sur le telephone."""
        from . import acces_mobile, qr

        c = conn()
        try:
            attente = stockage.nb_a_valider(c)
        finally:
            c.close()
        etat = acces_mobile.etat(config)
        esc = html.escape
        parties = ["<h1>Sur ton téléphone</h1>"]

        if etat.operationnel:
            adresse = etat.adresse
            parties.append(
                "<div class='carte' style='display:flex;gap:24px;flex-wrap:wrap;"
                "align-items:flex-start'>"
                "<div style='flex:0 0 auto;background:#fff;padding:8px;"
                "border-radius:10px;line-height:0'>"
                + qr.svg(adresse, pixels_par_module=6, titre="Adresse de BudgetBot")
                + "</div><div style='flex:1 1 280px'>"
                "<ol style='margin:0 0 12px;padding-left:20px;line-height:1.6'>"
                "<li>Sur ton téléphone, ouvre l'application <strong>Tailscale</strong> "
                "et vérifie qu'elle est <strong>connectée</strong>.</li>"
                "<li>Scanne ce code avec l'<strong>appareil photo</strong> : "
                "BudgetBot s'ouvre.</li>"
                "<li>Pour l'avoir comme une application : sur iPhone, dans Safari, "
                "<em>Partager</em> puis <strong>Sur l'écran d'accueil</strong> ; "
                "sur Android, dans Chrome, menu <em>⋮</em> puis "
                "<strong>Ajouter à l'écran d'accueil</strong>.</li></ol>"
                f"<div class='meta'>Adresse : <code>{esc(adresse)}</code></div>"
                "<div class='meta'>Autorisé : "
                f"{esc(', '.join(etat.autorises))}. Toute autre identité Tailscale "
                "est refusée.</div>"
                "<div class='meta'>Le téléphone affiche BudgetBot qui tourne sur ce "
                "PC : celui-ci doit rester allumé, session ouverte et sans mise en "
                "veille. Tes données ne quittent pas l'ordinateur.</div>"
                "<div class='meta'>Copie hors ligne : "
                + ("<strong>activée</strong>, le téléphone affiche tes derniers chiffres "
                   "même quand l'ordinateur est éteint." if config.copie_hors_ligne else
                   "désactivée.")
                + f" <a href='{url_for('page_reglages')}'>Réglages</a></div>"
                "</div></div>")
        else:
            def ligne(ok: bool, texte_ligne: str) -> str:
                marque = "✓" if ok else "✗"
                couleur = "var(--good)" if ok else "var(--crit)"
                return (f"<li><span style='color:{couleur};font-weight:700'>{marque}</span> "
                        f"{texte_ligne}</li>")
            parties.append(
                "<div class='carte'><p style='margin-top:0'>BudgetBot ne s'ouvre pour "
                "l'instant que sur cet ordinateur. Pour l'ouvrir aussi sur ton téléphone, il "
                "faut <strong>Tailscale</strong> (gratuit) sur cet ordinateur et sur le "
                "téléphone, connectés avec le <strong>même compte</strong>.</p>"
                "<ul style='list-style:none;padding:0;line-height:1.8'>"
                + ligne(etat.installe, "Tailscale installé sur cet ordinateur")
                + ligne(etat.connecte, "Tailscale connecté")
                + ligne(etat.https, "Certificats HTTPS activés sur ton réseau Tailscale")
                + ligne(etat.actif and etat.port_https is not None,
                        "Accès mobile de BudgetBot activé")
                + "</ul><p style='margin-bottom:0'>Pour tout faire d'un coup : dans "
                "le dossier de BudgetBot, double-clique sur <strong>Acces mobile"
                "</strong> (ou <code>python -m budgetbot mobile</code>). Il te guide "
                "pas à pas, puis affiche ici le code à scanner.</p></div>")
        return page("Sur ton téléphone", "".join(parties), "reglages", attente)

    @app.route("/reglages", methods=["GET", "POST"])
    def page_reglages():
        message, erreur = request.args.get("message"), request.args.get("erreur")

        if request.method == "POST":
            action = request.form.get("action", "")
            c = conn()
            try:
                if action == "alertes":
                    reglages.modifier_alertes(
                        config, request.form.get("seuil_warning"),
                        request.form.get("seuil_alerte"),
                        request.form.get("projection_activee") == "on",
                        request.form.get("seuil_projection"))
                    message = "Seuils d'alerte enregistrés."

                elif action.startswith("annuler_budget:"):
                    _, cle_a, mois_a = (action.split(":", 2) + ["", ""])[:3]
                    reglages.annuler_budget_date(config, cle_a, mois_a)
                    message = (f"Changement de budget de « {config.libelle_categorie(cle_a)} » "
                               f"prévu dès {mod_budget.libelle_mois(mois_a)} annulé : ces mois "
                               f"reprennent le budget précédent.")

                elif action == "mobile":
                    active = request.form.get("copie_hors_ligne") == "on"
                    reglages.modifier_mobile(config, active)
                    message = ("Copie hors ligne activée : ton téléphone gardera les "
                               "prochaines pages que tu consultes." if active else
                               "Copie hors ligne désactivée : chaque appareil l'effacera "
                               "à sa prochaine visite.")

                elif action.startswith("supprimer:"):
                    cle = action.split(":", 1)[1]
                    libelle = config.libelle_categorie(cle)
                    n = reglages.supprimer_categorie(c, config, cle)
                    message = (f"Catégorie « {libelle} » supprimée."
                               + (f" {n} opération(s) repassent en validation, "
                                  f"à reclasser." if n else ""))

                elif action == "categories":
                    modifs = {}
                    for cle in list(config.categories):
                        champs = {}
                        for champ in ("libelle", "type", "budget", "couleur"):
                            nom = f"{champ}__{cle}"
                            if nom in request.form:
                                champs[champ] = request.form.get(nom)
                        if champs:
                            modifs[cle] = champs
                    # Un budget est « touche » si sa valeur differe de celle affichee
                    # (champ cache origine__) ou si le champ a ete retape (touche__,
                    # pose par script.js). Comparer a la valeur AFFICHEE, pas a celle
                    # du mois de l'envoi : un onglet ouvert le 31 et envoye le 2
                    # n'ecrase pas un changement prevu.
                    touches = set()
                    for cle_t, champs_t in modifs.items():
                        if "budget" not in champs_t:
                            continue
                        if request.form.get(f"touche__{cle_t}") == "1":
                            touches.add(cle_t)
                            continue
                        origine = request.form.get(f"origine__{cle_t}")
                        try:
                            avant = float(origine.replace(",", ".")) if origine else None
                            apres = (float(champs_t["budget"].replace(",", "."))
                                     if (champs_t["budget"] or "").strip() else None)
                            if avant != apres:
                                touches.add(cle_t)
                        except (AttributeError, ValueError):
                            touches.add(cle_t)          # saisie a valider plus loin
                    mois_affiche = request.form.get("mois_affiche") or ""
                    if not MOIS_VALIDE.match(mois_affiche):
                        mois_affiche = mod_budget.mois_courant()
                    # Sans le champ a_partir_de (anciens formulaires, scripts) :
                    # comportement historique, le budget vaut pour tous les mois.
                    n = reglages.modifier_categories(
                        config, modifs, a_partir_de=request.form.get("a_partir_de"),
                        mois_affiche=mois_affiche,
                        budgets_touches=(touches if "mois_affiche" in request.form
                                         else None))
                    message = (f"{n} modification(s) enregistrée(s)." if n
                               else "Aucune modification.")

                elif action == "capital_epargne":
                    n = reglages.modifier_capital_epargne(config, {
                        k: request.form.get(f"capital__{k}") for k in config.categories
                        if config.type_categorie(k) == "epargne"
                        and f"capital__{k}" in request.form})
                    message = ("Capital d'épargne enregistré : les gains sont recalculés."
                               if n else "Aucune modification.")

                elif action == "ajouter":
                    cle = reglages.ajouter_categorie(
                        config, request.form.get("libelle", ""),
                        request.form.get("type", "depense"),
                        request.form.get("budget"), request.form.get("couleur"))
                    message = f"Catégorie « {config.libelle_categorie(cle)} » ajoutée."
            except reglages.ErreurReglage as exc:
                erreur = str(exc)
            finally:
                c.close()

            if erreur is None:
                return redirect(url_for("page_reglages", message=message))

        c = conn()
        try:
            attente = stockage.nb_a_valider(c)
            usage = {r["categorie"]: r["n"] for r in c.execute(
                "SELECT categorie, COUNT(*) n FROM visibles GROUP BY categorie")}
            suivi = mod_budget.suivi_epargne(c, config)
        finally:
            c.close()

        e = html.escape
        parties = ["<h1>Réglages</h1>",
                   "<div class='meta'>Enregistré dans "
                   "<code>config/personnalisation.yaml</code>, prioritaire sur "
                   "<code>config.yaml</code>. Pris en compte immédiatement, "
                   "bilans compris.</div>"]
        if message:
            parties.append(f"<div class='banniere ok'>{e(message)}</div>")
        if erreur:
            parties.append("<div class='banniere' style='border-left-color:var(--crit)'>"
                           f"{e(erreur)}</div>")

        # Telephone ---------------------------------------------------------
        mobile_actif = bool(config.acces_distant.get("actif"))
        copie = " checked" if config.copie_hors_ligne else ""
        parties.append(
            "<h2>Sur ton téléphone</h2><div class='carte'>"
            "<div style='display:flex;gap:12px;align-items:center;flex-wrap:wrap'>"
            "<span style='flex:1 1 260px'>"
            + ("Accès mobile <strong>activé</strong> (Tailscale)." if mobile_actif else
               "Accès mobile <strong>non activé</strong> : BudgetBot ne s'ouvre que "
               "sur cet ordinateur.")
            + "</span><a class='bouton secondaire' style='text-decoration:none' "
            f"href='{url_for('page_mobile')}'>"
            + ("Code à scanner" if mobile_actif else "Comment l'activer") + "</a></div>"
            "<form method='post' style='margin-top:14px'>"
            "<input type='hidden' name='action' value='mobile'>"
            f"<label class='option'><input type='checkbox' name='copie_hors_ligne'{copie}> "
            "Garder une <strong>copie consultable hors ligne</strong> sur mes appareils"
            "</label>"
            "<div class='meta' style='margin:6px 0 10px'>Le téléphone garde les dernières "
            "pages consultées (tableau de bord, catégories, bilans, comparaisons) et les "
            "affiche, datées "
            "et en lecture seule, quand l'ordinateur est éteint. Toute personne qui déverrouille "
            "le téléphone pourra les voir. Désactiver efface la copie à la prochaine "
            "visite de chaque appareil.</div>"
            "<button class='bouton' type='submit'>Enregistrer</button> "
            "<button class='bouton secondaire' type='button' onclick='effacerCopie()'>"
            "Effacer la copie de cet appareil</button></form></div>")

        # Sauvegarde ----------------------------------------------------------
        operations = sum(usage.values())
        confirmation = ("Remplacer les opérations et les réglages de BudgetBot sur cet "
                        "ordinateur par ceux de la sauvegarde ? L'état actuel est gardé "
                        "dans une sauvegarde automatique.")
        parties.append(
            "<h2 id='sauvegarde'>Sauvegarde et changement d'ordinateur</h2>"
            "<div class='carte'>"
            "<div class='meta' style='margin:0 0 12px'>Un seul fichier contient tes "
            "opérations, tes règles apprises, tes catégories, budgets et réglages, et "
            "tes relevés. Il se restaure sur un autre ordinateur, Windows, Mac ou Linux. "
            "<strong>Il contient toutes tes opérations</strong> : garde-le sur une clé "
            "USB ou un disque externe, jamais sur un service en ligne.</div>"
            f"<form method='post' action='{url_for('telecharger_sauvegarde')}' "
            "style='margin:0 0 16px'><button class='bouton' type='submit'>"
            "Télécharger une sauvegarde</button></form>"
            f"<form method='post' action='{url_for('restaurer_sauvegarde')}' "
            "enctype='multipart/form-data' class='champs'>"
            "<label>Restaurer une sauvegarde<input type='file' name='fichier' "
            "accept='.zip' required></label>"
            + (f"<label class='option' style='flex-direction:row;align-items:center;"
               f"gap:6px'><input type='checkbox' name='remplacer'> Remplacer mes "
               f"{operations} opérations actuelles</label>" if operations else "")
            + "<button class='bouton secondaire' type='submit' "
            f"data-confirm='{e(confirmation)}' "
            "onclick='return confirm(this.dataset.confirm)'>Restaurer</button></form>"
            "<div class='meta' style='margin:10px 0 0'>L'accès depuis le téléphone "
            "dépend de l'ordinateur : après une restauration, réactive-le avec "
            "« Acces mobile ».</div></div>")

        # Seuils ------------------------------------------------------------
        coche = " checked" if config.projection_activee else ""
        parties.append(
            "<h2>Seuils d'alerte</h2><div class='carte'><form method='post' class='champs'>"
            "<input type='hidden' name='action' value='alertes'>"
            f"<label>Avertissement à (% du budget)<input type='number' name='seuil_warning' "
            f"min='1' max='300' step='1' value='{config.seuil_warning * 100:g}'></label>"
            f"<label>Alerte à (% du budget)<input type='number' name='seuil_alerte' "
            f"min='1' max='300' step='1' value='{config.seuil_alerte * 100:g}'></label>"
            f"<label>Alerte si la projection atteint (%)<input type='number' "
            f"name='seuil_projection' min='1' max='300' step='1' "
            f"value='{config.seuil_projection * 100:g}'></label>"
            f"<label class='option' style='flex-direction:row;align-items:center;gap:6px'>"
            f"<input type='checkbox' name='projection_activee'{coche}> Projection de fin de mois"
            f"</label>"
            "<button class='bouton' type='submit'>Enregistrer</button>"
            "</form><div class='meta' style='margin:12px 0 0'>Pour une catégorie "
            "d'épargne, les seuils s'appliquent à l'envers : l'alerte se déclenche "
            "quand tu restes en dessous de l'objectif.</div></div>")

        # Categories -----------------------------------------------------------
        ce_mois = mod_budget.mois_courant()
        annee_ce_mois, num_ce_mois = int(ce_mois[:4]), int(ce_mois[5:7])
        mois_suivant = (f"{annee_ce_mois + (num_ce_mois == 12)}-"
                        f"{num_ce_mois % 12 + 1:02d}")
        choix_effet = [(ce_mois, f"à partir de ce mois-ci "
                                 f"({mod_budget.libelle_mois(ce_mois)})"),
                       (mois_suivant, f"à partir du mois prochain "
                                      f"({mod_budget.libelle_mois(mois_suivant)})")]
        if f"{annee_ce_mois + 1}-01" != mois_suivant:
            choix_effet.append((f"{annee_ce_mois + 1}-01",
                                f"à partir de janvier {annee_ce_mois + 1}"))
        if f"{annee_ce_mois}-01" != ce_mois:
            choix_effet.append((f"{annee_ce_mois}-01",
                                f"depuis janvier {annee_ce_mois} (début d'année)"))
        choix_effet.append(("toujours", "pour tous les mois, passés compris"))
        options_effet = "".join(f"<option value='{v}'>{e(t)}</option>"
                                for v, t in choix_effet)
        parties.append(
            "<h2>Catégories et budgets mensuels</h2>"
            "<form method='post'>"
            # Premier bouton du formulaire = bouton par defaut de la touche Entree.
            # Il DOIT etre l'enregistrement, jamais une suppression.
            "<div style='margin:0 0 10px;display:flex;gap:12px;align-items:center;"
            "flex-wrap:wrap'><button class='bouton' type='submit' "
            "name='action' value='categories'>Enregistrer les catégories</button>"
            "<label class='meta' style='margin:0'>Budgets modifiés : "
            f"<select name='a_partir_de'>{options_effet}</select></label>"
            f"<input type='hidden' name='mois_affiche' value='{ce_mois}'></div>"
            "<div class='meta' style='margin:-2px 0 10px'>Les mois déjà passés gardent "
            "leur budget : passer de 200 à 100 en 2027 ne change pas 2026. Seuls les "
            "budgets dont tu changes la valeur sont concernés.</div>"
            "<details class='meta' style='margin:0 0 12px'><summary style='cursor:pointer'>"
            "Ce que fait le <strong>type</strong> d'une catégorie</summary>"
            "<ul style='margin:8px 0 0;padding-left:18px'>"
            "<li><strong>Dépense</strong> : compte dans les dépenses ; son budget est un "
            "plafond. Un remboursement (montant +) la diminue.</li>"
            "<li><strong>Revenu</strong> : compte dans les revenus.</li>"
            "<li><strong>Épargne</strong> : argent mis de côté, qui reste à toi. Hors de "
            "l'excédent : un versement n'est pas une perte, un retrait n'est pas un "
            "revenu. Seul ce que tu retires au-delà de ce que tu as placé (le gain) "
            "compte, dans les revenus. Son budget est un objectif à atteindre.</li>"
            "<li><strong>Virement interne</strong> : argent entre tes propres comptes. Ni "
            "dépense ni revenu : hors de tous les totaux.</li>"
            "<li><strong>À classer</strong> (catégorie fixe, pas un type à choisir) : "
            "opérations sans catégorie. Elles comptent déjà (sorties dans les dépenses, "
            "entrées dans les revenus), mais hors de tout budget tant qu'elles y "
            "restent.</li>"
            "</ul><div style='margin-top:6px'>Pour une <strong>seule opération</strong>, "
            "sans toucher à sa catégorie : sur la page Validation, ou en ouvrant sa "
            "catégorie depuis le tableau de bord, décoche <em>Compter</em>, ou "
            "supprime-la.</div></details>"
            "<div class='carte' style='padding:0'><table>"
            "<thead><tr><th></th><th>Nom</th><th>Type</th>"
            "<th class='n'>Budget / mois</th><th class='n'>Opérations</th>"
            "<th></th></tr></thead><tbody>")

        for cle in config.categories_selectionnables():
            meta = config.categories[cle]
            type_cat = meta.get("type", "depense")
            verrou = reglages.type_verrouille(config, cle)
            avec_budget = type_cat in ("depense", "epargne")
            budget = config.budget_mensuel(cle, ce_mois)
            nb = usage.get(cle, 0)

            if verrou:
                cellule_type = (f"<span class='badge'>{e(reglages.LIBELLES_TYPES.get(type_cat, type_cat))}"
                                f"</span>")
            else:
                options = "".join(
                    f"<option value='{t}'{' selected' if t == type_cat else ''}>"
                    f"{e(reglages.LIBELLES_TYPES[t])}</option>"
                    for t in reglages.TYPES_EDITABLES)
                cellule_type = f"<select name='type__{cle}'>{options}</select>"

            valeur_budget = f"{budget:g}" if budget else ""
            cellule_budget = (
                f"<input type='number' name='budget__{cle}' min='0' step='0.01' "
                f"value='{valeur_budget}' placeholder='aucun'"
                f"{'' if avec_budget else ' disabled'}>"
                + (f"<input type='hidden' name='origine__{cle}' value='{valeur_budget}'>"
                   f"<input type='hidden' name='touche__{cle}' value=''>"
                   if avec_budget else ""))
            historique = config.historique_budget(cle) if avec_budget else []
            if historique:
                def montant_hist(valeur):
                    return (mod_budget.formater_montant(valeur, config.devise)
                            if valeur else "aucun")
                etapes = [e(f"{montant_hist(historique[0][1])} au départ")]
                for m, v in historique[1:]:
                    texte_etape = f"{montant_hist(v)} dès {mod_budget.libelle_mois(m)}"
                    confirmation = (f"Annuler le changement de budget de "
                                    f"« {meta.get('libelle', cle)} » prévu dès "
                                    f"{mod_budget.libelle_mois(m)} ? Ces mois reprendront "
                                    f"le budget précédent.")
                    etapes.append(
                        f"{e(texte_etape)} <button class='bouton-croix' type='submit' "
                        f"name='action' value='annuler_budget:{cle}:{e(m)}' "
                        f"title='Annuler ce changement' aria-label='Annuler : {e(texte_etape)}' "
                        f"data-confirm='{e(confirmation)}' "
                        f"onclick='return confirm(this.dataset.confirm)'>✕</button>")
                cellule_budget += (f"<div class='meta' style='margin:4px 0 0;"
                                   f"white-space:normal'>{' → '.join(etapes)}</div>")

            if cle in config.categories_de_base:
                cellule_suppr = ""
            else:
                avertissement = (f"{nb} opération(s) repasseront en validation. "
                                 if nb else "")
                # Texte de confirmation dans un data-attribut, lu par JS : aucun
                # libelle (apostrophe comprise) ne peut casser le script et
                # laisser partir une suppression sans confirmation.
                texte_confirmation = (f"Supprimer « {meta.get('libelle', cle)} » ? "
                                      f"{avertissement}")
                cellule_suppr = (
                    f"<button class='bouton danger petit' type='submit' "
                    f"name='action' value='supprimer:{cle}' "
                    f"data-confirm='{e(texte_confirmation)}' "
                    f"onclick='return confirm(this.dataset.confirm)'>Supprimer</button>")

            parties.append(
                "<tr>"
                f"<td><input type='color' name='couleur__{cle}' "
                f"value='{e(meta.get('couleur', '#888888'))}'></td>"
                f"<td><input type='text' name='libelle__{cle}' "
                f"value='{e(meta.get('libelle', cle))}' maxlength='40'></td>"
                f"<td>{cellule_type}</td>"
                f"<td class='n'>{cellule_budget}</td>"
                + (f"<td class='n'><a href='"
                   f"{url_for('categorie_detail', cle=cle, periode='tout')}'>{nb}</a></td>"
                   if nb else "<td class='n'>0</td>")
                + 
                f"<td class='n'>{cellule_suppr}</td>"
                "</tr>")

        parties.append(
            "</tbody></table></div>"
            "<div style='display:flex;gap:12px;align-items:center;flex-wrap:wrap'>"
            "<button class='bouton' type='submit' name='action' value='categories'>"
            "Enregistrer les catégories</button>"
            "<span class='meta' style='margin:0'>Budget vide = pas de suivi. Pour "
            "l'épargne, le budget est un objectif mensuel à atteindre.</span></div>"
            "</form>")

        # Epargne : capital deja place avant les releves -------------------------
        cles_epargne = [k for k in config.categories_selectionnables()
                        if config.type_categorie(k) == "epargne"]
        if cles_epargne:
            d = config.devise

            def fmt(valeur):
                return mod_budget.formater_montant(valeur, d)
            champs, etats = [], []
            for k in cles_epargne:
                nom = config.libelle_categorie(k)
                initial = config.capital_initial(k)
                champs.append(
                    f"<label>{e(nom)} : déjà placé avant tes relevés"
                    f"<input type='number' name='capital__{k}' min='0' step='0.01' "
                    f"value='{initial:g}' placeholder='0'></label>")
                gains_k = round(sum(v for (_, ck), v in suivi.gains.items() if ck == k), 2)
                etats.append(
                    f"<li><strong>{e(nom)}</strong> : capital estimé "
                    f"{e(fmt(suivi.capital.get(k, 0.0)))} ("
                    + (f"{e(fmt(initial))} au départ, " if initial else "")
                    + f"{e(fmt(suivi.verse.get(k, 0.0)))} placés, "
                    f"{e(fmt(suivi.retire.get(k, 0.0)))} retirés)"
                    + (f", dont {e(fmt(gains_k))} de gains comptés en revenus"
                       if gains_k else "") + ".</li>")
            parties.append(
                "<h2 id='epargne'>Épargne déjà placée</h2><div class='carte'>"
                "<div class='meta' style='margin:0 0 12px'>Placer de l'argent ne crée pas "
                "de déficit, le reprendre n'est pas un revenu : c'est ton argent qui "
                "change de compte. Seul ce que tu retires <strong>au-delà</strong> de ce "
                "que tu as placé est un gain, compté dans tes revenus. Si tu avais déjà "
                "de l'épargne avant ton premier relevé importé, indique-la ici : sinon, "
                "la retirer passerait pour un gain.</div>"
                "<form method='post' class='champs'>"
                "<input type='hidden' name='action' value='capital_epargne'>"
                + "".join(champs)
                + "<button class='bouton' type='submit'>Enregistrer</button></form>"
                "<ul class='meta' style='margin:12px 0 0;padding-left:18px'>"
                + "".join(etats) + "</ul></div>")

        # Nouvelle categorie ----------------------------------------------------
        options = "".join(f"<option value='{t}'>{e(reglages.LIBELLES_TYPES[t])}</option>"
                          for t in reglages.TYPES_EDITABLES)
        parties.append(
            "<h2>Nouvelle catégorie</h2><div class='carte'>"
            "<form method='post' class='champs'>"
            "<input type='hidden' name='action' value='ajouter'>"
            "<label>Nom<input type='text' name='libelle' maxlength='40' required "
            "placeholder='ex. Restaurants'></label>"
            f"<label>Type<select name='type'>{options}</select></label>"
            "<label>Budget / mois<input type='number' name='budget' min='0' "
            "step='0.01' placeholder='aucun'></label>"
            f"<label>Couleur<input type='color' name='couleur' "
            f"value='{reglages.couleur_suggeree(config)}'></label>"
            "<button class='bouton' type='submit'>Ajouter</button>"
            "</form><div class='meta' style='margin:12px 0 0'>Pour qu'elle se "
            "remplisse automatiquement, ajoute un motif dans l'onglet "
            "<em>Règles apprises</em> (ex. « RESTAURANT »), ou corrige quelques "
            "lignes en validation : BudgetBot retiendra.</div></div>")

        return page("Réglages", "".join(parties), "reglages", attente)


    @app.route("/sauvegarde", methods=["POST"])
    def telecharger_sauvegarde():
        """Le fichier de sauvegarde, fabrique a la demande, jamais garde ici."""
        dossier = tempfile.mkdtemp(prefix="budgetbot_telechargement_")
        c = conn()
        try:
            chemin = Path(dossier) / sauvegarde.nom_fichier()
            sauvegarde.creer(c, config, chemin)
            donnees = chemin.read_bytes()
        finally:
            c.close()
            shutil.rmtree(dossier, ignore_errors=True)
        reponse = Response(donnees, mimetype="application/zip")
        reponse.headers["Content-Disposition"] = (
            f'attachment; filename="{sauvegarde.nom_fichier()}"')
        reponse.headers["Cache-Control"] = "no-store"
        return reponse

    @app.route("/restauration", methods=["POST"])
    def restaurer_sauvegarde():
        envoye = request.files.get("fichier")
        if not envoye or not envoye.filename:
            return redirect(url_for("page_reglages", erreur="Choisis un fichier de sauvegarde."))
        dossier = tempfile.mkdtemp(prefix="budgetbot_restauration_")
        try:
            chemin = Path(dossier) / "sauvegarde.zip"
            envoye.save(chemin)
            c = conn()
            try:
                contenu, avertissements = sauvegarde.restaurer(
                    chemin, c, config, remplacer=request.form.get("remplacer") == "on")
            finally:
                c.close()
        except sauvegarde.ErreurSauvegarde as exc:
            return redirect(url_for("page_reglages", erreur=str(exc)))
        finally:
            shutil.rmtree(dossier, ignore_errors=True)
        return redirect(url_for("page_reglages", message=(
            f"Sauvegarde restaurée : {contenu.resume()}. " + " ".join(avertissements))))

    # -- detail d'une categorie ---------------------------------------------
    def _compte_court(compte: str) -> str:
        compte = compte or ""
        if compte.isdigit() and len(compte) > 4:
            return "••" + compte[-4:]
        return compte.replace("_", " ")

    @app.route("/categorie/<cle>", methods=["GET", "POST"])
    def categorie_detail(cle: str):
        if cle not in config.categories:
            abort(404)
        c = conn()
        try:
            code = _code_demande(c, "periode")
            periode = mod_budget.construire_periode(c, code)

            if request.method == "POST":
                tous = request.form.get("appliquer_tous") == "on"
                # Les cases « Compter » ne sont lues que si le formulaire les
                # contenait : une page plus ancienne (copie hors ligne...) ne doit
                # pas tout decompter en les envoyant absentes.
                avec_comptage = request.form.get("comptage") == "1"
                choix, par_libelle, a_compter, a_exclure = [], {}, [], []
                for uid in request.form.getlist("uid"):
                    tx = stockage.transaction(c, uid)
                    if tx is None:
                        continue
                    if avec_comptage:
                        compter = request.form.get(f"compter__{uid}") == "on"
                        if compter and tx["exclue"] == stockage.NON_COMPTEE:
                            a_compter.append(uid)
                        elif not compter and tx["exclue"] == stockage.COMPTEE:
                            a_exclure.append(uid)
                    nouvelle = request.form.get(f"cat__{uid}")
                    if (not nouvelle or nouvelle == tx["categorie"]
                            or nouvelle not in config.categories):
                        continue
                    choix.append({"uid": uid, "categorie": nouvelle})
                    if tx["signature"]:
                        par_libelle[tx["signature"]] = nouvelle
                messages = []
                if a_exclure:
                    n = stockage.changer_comptage(c, a_exclure, stockage.NON_COMPTEE)
                    messages.append(f"{n} opération(s) ne sont plus comptées : toujours "
                                    f"affichées, mais hors de tous les chiffres.")
                if a_compter:
                    n = stockage.changer_comptage(c, a_compter, stockage.COMPTEE)
                    messages.append(f"{n} opération(s) de nouveau comptée(s).")
                if choix:
                    resultat = apprentissage.valider_transactions(c, config, choix,
                                                                  propager=True)
                    etendues = 0
                    if tous:
                        for signature, categorie in par_libelle.items():
                            etendues += stockage.reclasser_libelle_partout(
                                c, signature, categorie)
                    apprentissage.reentrainer(c, config)
                    messages.append(
                        f"{resultat.corrigees} opération(s) reclassée(s)"
                        + (f", plus {etendues} autre(s) au même libellé" if etendues else "")
                        + ". BudgetBot s'en souviendra aux prochains imports.")
                return redirect(url_for("categorie_detail", cle=cle, periode=code,
                                        message=" ".join(messages) or "Aucune modification."))

            mois = list(periode.mois)
            if mois:
                marques = ",".join("?" * len(mois))
                operations = c.execute(
                    f"SELECT * FROM visibles WHERE categorie=? AND mois IN ({marques}) "
                    "ORDER BY date_op DESC, uid", [cle, *mois]).fetchall()
                supprimees = c.execute(
                    f"SELECT * FROM transactions WHERE categorie=? AND mois IN ({marques}) "
                    f"AND exclue = {stockage.SUPPRIMEE} ORDER BY date_op DESC, uid",
                    [cle, *mois]).fetchall()
            else:
                operations, supprimees = [], []
            attente = stockage.nb_a_valider(c)
            gains_cat = (mod_budget.suivi_epargne(c, config).gains_sur(periode.mois, cle)
                         if config.type_categorie(cle) == "epargne" else 0.0)
            selecteur = _selecteur_periode(
                c, code, lambda p: url_for("categorie_detail", cle=cle, periode=p))
        finally:
            c.close()

        e = html.escape
        d = config.devise
        libelle = config.libelle_categorie(cle)
        type_cat = config.type_categorie(cle)

        comptees = [o for o in operations if o["exclue"] == stockage.COMPTEE]
        non_comptees = [o for o in operations if o["exclue"] != stockage.COMPTEE]
        entrees = round(sum(o["montant"] for o in comptees if o["montant"] > 0), 2)
        sorties = round(-sum(o["montant"] for o in comptees if o["montant"] < 0), 2)
        net = round(entrees - sorties, 2)
        retour = url_for("categorie_detail", cle=cle, periode=code)

        parties = [
            f"<div class='meta' style='margin:0 0 6px'><a href='"
            f"{url_for('tableau_bord', periode=code)}'>← Tableau de bord</a></div>",
            f"<h1><span class='puce' style='background:{e(config.couleur(cle))};"
            f"width:14px;height:14px'></span>{e(libelle)}</h1>",
            selecteur,
        ]
        message = request.args.get("message")
        if message:
            parties.append(f"<div class='banniere ok'>{e(message)}</div>")

        tuiles = [("Opérations comptées", str(len(comptees))),
                  ("Sorties", mod_rapport._fmt(sorties, d)),
                  ("Entrées", mod_rapport._fmt(entrees, d)),
                  ("Net", ("+" if net > 0 else "") + mod_budget.formater_montant(net, d))]
        budget = (config.budget_periode(cle, periode.mois)
                  if type_cat in ("depense", "epargne") and periode.nb_mois else None)
        mois_budgetes = [m for m in periode.mois if config.budget_mensuel(cle, m)]
        if budget:
            tuiles.append(("Budget " + ("objectif" if type_cat == "epargne" else "période")
                           + (f" ({len(mois_budgetes)} mois sur {periode.nb_mois})"
                              if len(mois_budgetes) < periode.nb_mois else ""),
                           mod_rapport._fmt(budget, d)))
        if gains_cat:
            tuiles.append(("Gains (en revenus)", "+" + mod_budget.formater_montant(gains_cat, d)))
        if non_comptees:
            net_nc = round(sum(o["montant"] for o in non_comptees), 2)
            tuiles.append(("Non comptées", f"{len(non_comptees)} · "
                           + ("+" if net_nc > 0 else "")
                           + mod_budget.formater_montant(net_nc, d)))
        parties.append("<div class='tuiles'>" + "".join(
            f"<div class='tuile'><div class='k'>{e(k)}</div><div class='v'>{e(v)}</div></div>"
            for k, v in tuiles) + "</div>")

        explications = {
            "transfert": "Virements entre tes comptes : exclus des dépenses et des revenus.",
            "technique": "Opérations non classées : déjà comptées (sorties dans les "
                         "dépenses, entrées dans les revenus), mais hors de tout budget "
                         "tant qu'elles restent ici. Choisis leur catégorie.",
            "epargne": "Net négatif = argent placé ; positif = argent repris. Hors de "
                       "l'excédent : seule la part d'un retrait qui dépasse ce que tu as "
                       "placé est un gain, compté dans tes revenus. Le capital déjà "
                       "placé avant tes relevés se règle dans Réglages.",
        }
        if type_cat in explications:
            parties.append(f"<div class='meta' style='margin:10px 0 0'>"
                           f"{e(explications[type_cat])}</div>")

        if not operations:
            parties.append("<div class='carte' style='margin-top:18px'><div class='vide'>"
                           "Aucune opération dans cette catégorie sur la période."
                           "</div></div>")
            parties.append(_bloc_supprimees(supprimees, retour))
            return page(libelle, "".join(parties), "accueil", attente)

        options_cat = config.categories_selectionnables()
        parties.append(
            "<h2>Opérations</h2><form method='post'>"
            # Premier bouton = bouton de la touche Entree : l'enregistrement,
            # jamais une suppression.
            "<div class='carte' style='display:flex;gap:16px;align-items:center;"
            "flex-wrap:wrap'>"
            "<button class='bouton' type='submit'>Enregistrer les changements</button>"
            "<label class='option'><input type='checkbox' name='appliquer_tous'> "
            "Appliquer aussi aux autres opérations du même libellé, déjà validées "
            "comprises</label></div>"
            "<div class='meta' style='margin:0 0 10px'>Décoche <strong>Compter</strong> pour "
            "garder une opération affichée sans qu'elle entre dans aucun chiffre "
            "(totaux, budgets, bilans, graphiques, comparaisons). <strong>Supprimer</strong> "
            "la retire de partout ; elle reste récupérable en bas de cette page et ne "
            "revient pas si tu réimportes le même relevé.</div>"
            "<input type='hidden' name='comptage' value='1'>"
            f"<input type='hidden' name='retour' value='{e(retour)}'>"
            # Sept colonnes : sur un ecran moyen, le tableau defile sur le cote plutot
            # que de couper « Supprimer ».
            "<div class='carte defile-x' style='padding:0;margin-top:0'>"
            "<table class='cartes-mobile sans-coche'>"
            "<thead><tr><th>Date</th><th>Libellé</th><th class='n'>Montant</th>"
            "<th>Catégorie</th><th>Compte</th><th>Compter</th><th></th></tr></thead><tbody>")

        for o in operations:
            montant = float(o["montant"])
            options = "".join(
                f"<option value='{k}'{' selected' if k == o['categorie'] else ''}>"
                f"{e(config.libelle_categorie(k))}</option>" for k in options_cat)
            en_attente = ("<span class='badge b-defaut' style='margin-left:6px'>à valider"
                          "</span>" if o["statut"] == "a_valider" else "")
            compte = o["exclue"] == stockage.COMPTEE
            confirmation = (f"Supprimer « {o['libelle']} » "
                            f"({mod_budget.formater_montant(montant, d)}) ? Elle sort de "
                            f"tous les chiffres et des listes ; tu pourras la restaurer.")
            parties.append(
                f"<tr{'' if compte else ' class=non-comptee'}>"
                f"<td class='c-date' style='white-space:nowrap'>{e(o['date_op'])}</td>"
                f"<td class='libelle c-libelle' title='{e(o['libelle'])}'>"
                f"{e(o['libelle'])}{en_attente}"
                + ("" if compte else "<span class='badge' style='margin-left:6px'>"
                                     "non comptée</span>")
                + "</td>"
                f"<td class='n c-montant {'negatif' if montant < 0 else 'positif'}'>"
                f"{mod_budget.formater_montant(montant, d)}</td>"
                f"<td class='c-cat'><input type='hidden' name='uid' value='{e(o['uid'])}'>"
                f"<select name='cat__{e(o['uid'])}' data-sig='{e(o['signature'])}'>"
                f"{options}</select></td>"
                f"<td class='c-source'><span class='badge'>"
                f"{e(_compte_court(o['compte']))}</span></td>"
                f"<td class='c-compter'><label><input type='checkbox' "
                f"name='compter__{e(o['uid'])}'{' checked' if compte else ''}> Compter"
                "</label></td>"
                f"<td class='c-action'><button class='bouton-croix' type='submit' "
                f"formaction='{url_for('supprimer_operation')}' name='operation' "
                f"value='{e(o['uid'])}' data-confirm='{e(confirmation)}' "
                "onclick='return confirm(this.dataset.confirm)'>Supprimer</button></td>"
                "</tr>")

        parties.append("</tbody></table></div></form>")
        parties.append(_bloc_supprimees(supprimees, retour))
        return page(libelle, "".join(parties), "accueil", attente)

    def _bloc_supprimees(supprimees, retour: str) -> str:
        """Operations supprimees de la page : repliees, une par une restaurables."""
        if not supprimees:
            return ""
        e, d = html.escape, config.devise
        lignes = "".join(
            f"<tr><td class='c-date' style='white-space:nowrap'>{e(o['date_op'])}</td>"
            f"<td class='libelle' title='{e(o['libelle'])}'>{e(o['libelle'])}</td>"
            f"<td class='n'>{mod_budget.formater_montant(float(o['montant']), d)}</td>"
            f"<td class='n'><form method='post' action='{url_for('restaurer_operation')}' "
            f"style='margin:0'><input type='hidden' name='operation' value='{e(o['uid'])}'>"
            f"<input type='hidden' name='retour' value='{e(retour)}'>"
            "<button class='bouton secondaire petit' type='submit'>Restaurer</button>"
            "</form></td></tr>" for o in supprimees)
        return ("<details class='carte' style='margin-top:18px'><summary class='meta' "
                f"style='margin:0;cursor:pointer'>{len(supprimees)} opération(s) supprimée(s) "
                "sur cette période : hors de tous les chiffres et des listes</summary>"
                "<table style='margin-top:10px'><tbody>" + lignes + "</tbody></table></details>")

    def _retour_sur(cible: str | None) -> str:
        """Page ou revenir : une adresse de BudgetBot seulement, jamais un autre site."""
        cible = cible or ""
        if cible.startswith("/") and not cible.startswith("//") and "\\" not in cible:
            return cible
        return url_for("tableau_bord")

    @app.route("/operation/supprimer", methods=["POST"])
    def supprimer_operation():
        c = conn()
        try:
            n = stockage.changer_comptage(c, [request.form.get("operation", "")],
                                          stockage.SUPPRIMEE)
        finally:
            c.close()
        cible = _retour_sur(request.form.get("retour"))
        separateur = "&" if "?" in cible else "?"
        message = ("Opération supprimée : elle n'apparaît plus et ne compte plus nulle part. "
                   "Tu peux la restaurer en bas de la page." if n else "Rien à supprimer.")
        return redirect(cible + separateur + "message=" + quote(message))

    @app.route("/operation/restaurer", methods=["POST"])
    def restaurer_operation():
        c = conn()
        try:
            n = stockage.changer_comptage(c, [request.form.get("operation", "")],
                                          stockage.COMPTEE)
        finally:
            c.close()
        cible = _retour_sur(request.form.get("retour"))
        separateur = "&" if "?" in cible else "?"
        message = "Opération restaurée : elle compte de nouveau." if n else "Rien à restaurer."
        return redirect(cible + separateur + "message=" + quote(message))

    # -- import -------------------------------------------------------------
    def _fichier_incoming(nom: str) -> Path:
        """Resout un nom de fichier DANS le dossier de depot, sans echappatoire.

        Le nom vient d'un formulaire : on le nettoie, puis on verifie que le
        chemin resolu reste bien sous ce dossier (pas de ../../).
        """
        propre = secure_filename(nom or "")
        if not propre:
            abort(400, "Nom de fichier invalide.")
        chemin = (depot / propre).resolve()
        if not chemin.is_relative_to(depot.resolve()):
            abort(400, "Chemin de fichier refusé.")
        return chemin

    def _analyser(c, chemin: Path) -> dict:
        """Lecture + categorisation a blanc, sans rien ecrire en base."""
        lignes, detection, empreinte = ingestion.lire_releve(chemin, config)
        lignes, compteur = categorisation.categoriser_lot(lignes, config, c)
        deja = stockage.uids_existants(c, [l["uid"] for l in lignes])
        return {"lignes": lignes, "detection": detection, "empreinte": empreinte,
                "compteur": compteur, "deja": deja,
                "nouvelles": [l for l in lignes if l["uid"] not in deja]}

    @app.route("/importer")
    def importer():
        c = conn()
        try:
            attente = stockage.nb_a_valider(c)
            vide = not stockage.statistiques(c)["transactions"]
        finally:
            c.close()

        deposes = (sorted(depot.glob("*.csv"), key=lambda p: -p.stat().st_mtime)
                   if depot.exists() else [])

        parties = ["<h1>Importer un relevé</h1>",
                   "<div class='meta'>Le fichier est lu sur place. Rien n'est "
                   "enregistré tant que tu n'as pas confirmé l'aperçu.</div>"]

        message = request.args.get("message")
        if message:
            parties.append(f"<div class='banniere'>{html.escape(message)}</div>")
        if vide:
            parties.append(
                "<div class='meta'>Tu utilisais déjà BudgetBot sur un autre ordinateur ? "
                f"<a href='{url_for('page_reglages')}#sauvegarde'>Restaure ta sauvegarde</a> "
                "plutôt que de tout réimporter.</div>")

        parties.append(
            "<div class='carte'>"
            "<form method='post' action='" + url_for("importer_apercu") + "' "
            "enctype='multipart/form-data'>"
            "<div class='depot'>"
            "<input type='file' name='fichier' accept='.csv,.txt' required>"
            "<button class='bouton' type='submit'>Analyser ce fichier</button>"
            "</div>"
            "<div class='meta' style='margin:12px 0 0'>Formats acceptés : CSV "
            "de n'importe quelle banque. Le séparateur, l'encodage, les colonnes "
            "et le format de date sont détectés automatiquement.</div>"
            "</form></div>")

        if deposes:
            parties.append("<h2>Fichiers déjà dans "
                           f"{html.escape(depot_affiche)}</h2>"
                           "<div class='carte' style='padding:0'><table><tbody>")
            for chemin in deposes[:15]:
                taille = chemin.stat().st_size
                parties.append(
                    f"<tr><td>{chemin.name}</td>"
                    f"<td class='n'>{taille // 1024 or 1} Ko</td>"
                    f"<td class='n'><form method='post' action='"
                    f"{url_for('importer_apercu')}' style='margin:0'>"
                    f"<input type='hidden' name='existant' value='{chemin.name}'>"
                    f"<button class='bouton secondaire' type='submit'>Analyser"
                    f"</button></form></td></tr>")
            parties.append("</tbody></table></div>")

        return page("Importer", "".join(parties), "importer", attente)

    @app.route("/importer/apercu", methods=["POST"])
    def importer_apercu():
        # Soit un fichier televerse, soit un fichier deja present dans incoming.
        if request.form.get("existant"):
            chemin = _fichier_incoming(request.form["existant"])
            if not chemin.exists():
                return redirect(url_for("importer", message="Fichier introuvable."))
        else:
            envoye = request.files.get("fichier")
            if not envoye or not envoye.filename:
                return redirect(url_for("importer", message="Aucun fichier fourni."))
            chemin = _fichier_incoming(envoye.filename)
            depot.mkdir(parents=True, exist_ok=True)
            envoye.save(chemin)

        c = conn()
        try:
            attente = stockage.nb_a_valider(c)
            try:
                analyse = _analyser(c, chemin)
            except ErreurIngestion as exc:
                corps = (
                    "<h1>Import impossible</h1>"
                    f"<div class='carte'><strong>{html.escape(chemin.name)}</strong>"
                    f"<pre class='erreur'>{html.escape(str(exc))}</pre>"
                    "<div class='meta' style='margin-top:10px'>Tu peux forcer le "
                    "format dans <code>config/config.yaml</code>, section "
                    "<code>csv_mapping</code>.</div>"
                    f"<div style='margin-top:14px'><a class='bouton secondaire' "
                    f"href='{url_for('importer')}'>Retour</a></div></div>")
                return page("Import impossible", corps, "importer", attente)

            precedent = stockage.import_deja_vu(c, analyse["empreinte"])
        finally:
            c.close()

        detection = analyse["detection"]
        nouvelles, deja = len(analyse["nouvelles"]), len(analyse["deja"])

        parties = [f"<h1>Aperçu — {html.escape(chemin.name)}</h1>",
                   "<div class='meta'>Vérifie que la lecture est correcte, "
                   "puis confirme. Rien n'est encore enregistré.</div>"]

        if precedent:
            parties.append(
                f"<div class='banniere'>Ce fichier a déjà été importé le "
                f"{precedent['cree_le'][:10]}. Tu peux confirmer sans risque : "
                f"les doublons sont ignorés.</div>")

        tuiles = [("Lignes lues", str(detection.lignes_lues)),
                  ("Nouvelles", str(nouvelles)),
                  ("Doublons ignorés", str(deja)),
                  ("Écartées", str(detection.lignes_ignorees))]
        parties.append("<div class='tuiles'>" + "".join(
            f"<div class='tuile'><div class='k'>{k}</div><div class='v'>{v}</div></div>"
            for k, v in tuiles) + "</div>")

        # Ce que la detection a conclu
        parties.append("<h2>Format détecté</h2><div class='carte'><table><tbody>")
        sep = {"\t": "TAB", " ": "ESPACE"}.get(detection.separateur,
                                               detection.separateur)
        infos = [("Encodage", detection.encodage), ("Séparateur", sep),
                 ("Ligne d'en-tête", str(detection.ligne_entete)),
                 ("Format de date", detection.format_date),
                 ("Montants", detection.convention_montant)]
        infos += [(f"Colonne {role}", str(col))
                  for role, col in detection.colonnes_detectees.items()]
        for cle, valeur in infos:
            parties.append(f"<tr><td style='color:var(--muted)'>{html.escape(cle)}"
                           f"</td><td>{html.escape(valeur)}</td></tr>")
        parties.append("</tbody></table></div>")

        for avert in detection.avertissements:
            parties.append(f"<div class='banniere'>{html.escape(avert)}</div>")

        # Repartition des propositions
        etiquettes = {"appris": "règles apprises (tes corrections)",
                      "regle": "règles de config/rules.yaml",
                      "ml": "classifieur de secours",
                      "defaut": "non reconnues, à classer à la main"}
        parties.append("<h2>Catégorisation proposée</h2>"
                       "<div class='carte'><table><tbody>")
        for source, nb in analyse["compteur"].items():
            if nb:
                parties.append(f"<tr><td class='n' style='width:60px'>{nb}</td>"
                               f"<td>{etiquettes.get(source, source)}</td></tr>")
        parties.append("</tbody></table></div>")

        # Apercu reel : ici on est en local face a l'utilisateur, pas dans un log,
        # donc on montre les vrais libelles -- c'est tout l'interet du controle.
        apercu = analyse["nouvelles"][:12] or analyse["lignes"][:12]
        if apercu:
            parties.append("<h2>Premières lignes</h2>"
                           "<div class='carte' style='padding:0'><table><thead><tr>"
                           "<th>Date</th><th>Libellé</th><th class='n'>Montant</th>"
                           "<th>Catégorie proposée</th></tr></thead><tbody>")
            for l in apercu:
                classe = "negatif" if l["montant"] < 0 else "positif"
                parties.append(
                    f"<tr><td style='white-space:nowrap'>{l['date_op']}</td>"
                    f"<td class='libelle'>{html.escape(l['libelle'])}</td>"
                    f"<td class='n {classe}'>"
                    f"{mod_budget.formater_montant(l['montant'], config.devise)}</td>"
                    f"<td><span class='puce' style='background:"
                    f"{config.couleur(l['categorie'])}'></span>"
                    f"{html.escape(config.libelle_categorie(l['categorie']))}</td></tr>")
            parties.append("</tbody></table></div>")

        parties.append(
            "<div class='barre-actions'>"
            f"<form method='post' action='{url_for('importer_confirmer')}' "
            f"style='margin:0'>"
            f"<input type='hidden' name='fichier' value='{html.escape(chemin.name)}'>"
            f"<button class='bouton' type='submit'>"
            f"Confirmer l'import de {nouvelles} opération(s)</button></form>"
            f"<a class='bouton secondaire' href='{url_for('importer')}' "
            f"style='text-decoration:none'>Annuler</a></div>")

        return page("Aperçu de l'import", "".join(parties), "importer", attente)

    @app.route("/importer/confirmer", methods=["POST"])
    def importer_confirmer():
        chemin = _fichier_incoming(request.form.get("fichier", ""))
        if not chemin.exists():
            return redirect(url_for("importer", message="Fichier introuvable."))

        c = conn()
        try:
            try:
                analyse = _analyser(c, chemin)
            except ErreurIngestion as exc:
                return redirect(url_for("importer", message=html.escape(str(exc))))

            lignes = analyse["lignes"]
            dates = sorted(l["date_op"] for l in lignes)
            import_id = stockage.enregistrer_import(
                c, chemin.name, analyse["empreinte"], len(lignes),
                dates[0], dates[-1])
            nouvelles, doublons = stockage.inserer_transactions(c, lignes, import_id)
            stockage.cloturer_import(c, import_id, nouvelles, doublons)
            # Apres insertion : la contrepartie d'un virement peut venir d'un
            # releve importe plus tot, d'une autre banque.
            appariees = virements_internes.apparier(c, config)
        finally:
            c.close()

        message = (f"{nouvelles} opération(s) importée(s) depuis {chemin.name}, "
                   f"{doublons} doublon(s) ignoré(s).")
        if appariees:
            message += (f" {appariees} ligne(s) reconnue(s) comme virement interne "
                        f"entre tes comptes.")
        return redirect(url_for("valider", message=message))

    # -- rapport -------------------------------------------------------------
    def _valider_mois(mois: str) -> str:
        """Accepte tout code de periode : AAAA-MM, AAAA ou tout."""
        if not mod_budget.code_periode_valide(mois):
            abort(404)
        return mois

    def _anonymiser_par_defaut() -> bool:
        """Reglage rapport.anonymiser_par_defaut, relu a chaque requete."""
        return bool(config.rapport.get("anonymiser_par_defaut", False))

    def _rapport_a_jour(c, mois: str, anonyme: bool = False) -> Path | None:
        """Rapport deja genere ET plus recent que TOUT ce qui le determine.

        Regenerer prend quelques secondes (matplotlib) : inutile de le refaire a
        chaque affichage. Mais un cache ne doit jamais survivre a ce qui change
        son contenu, et trois choses le changent :
          - les transactions du mois (import, validation, correction) ;
          - la configuration (budgets, seuils, categories, regles) ;
          - le code lui-meme (une correction de calcul doit se voir).
        Ne surveiller que le premier laisserait afficher indefiniment un rapport
        calcule par une version fautive.

        `anonyme` choisit le fichier : chaque version a le sien (voir
        rapport.nom_rapport), si bien qu'une demande anonymisee ne peut jamais
        recevoir le cache aux vrais libelles.
        """
        chemin = (dossier_rapports(app.config["CHEMIN_DB"])
                  / mod_rapport.nom_rapport(mois, anonyme, "html"))
        if not chemin.exists():
            return None
        age_rapport = chemin.stat().st_mtime

        couverts = list(mod_budget.construire_periode(c, mois).mois)
        if couverts:
            marques = ",".join("?" * len(couverts))
            derniere = c.execute(
                f"SELECT MAX(maj_le) m FROM transactions WHERE mois IN ({marques})",
                couverts).fetchone()["m"]
        else:
            derniere = None
        if derniere:
            try:
                if datetime.fromisoformat(derniere).timestamp() > age_rapport:
                    return None
            except ValueError:
                return None

        for source in _sources_du_rapport(config):
            if source.stat().st_mtime > age_rapport:
                return None
        return chemin

    @app.route("/rapport")
    def rapport_defaut():
        c = conn()
        try:
            disponibles = stockage.mois_disponibles(c)
        finally:
            c.close()
        if not disponibles:
            return redirect(url_for("importer",
                                    message="Importe d'abord un relevé."))
        return redirect(url_for("rapport_mois", mois=disponibles[0]))

    @app.route("/rapport/<mois>")
    def rapport_mois(mois: str):
        _valider_mois(mois)
        c = conn()
        try:
            attente = stockage.nb_a_valider(c)
            disponibles = stockage.mois_disponibles(c)
            if request.args.get("regenerer"):
                mod_rapport.generer(c, config, mois, formats=("html", "md"),
                                    anonymiser=_anonymiser_par_defaut())
        finally:
            c.close()

        c = conn()
        try:
            selecteur = _selecteur_periode(
                c, mois, lambda p: url_for("rapport_mois", mois=p))
            bloc_evolution = _bloc_evolution(c, mod_budget.construire_periode(c, mois))
        finally:
            c.close()
        parties = [f"<h1>Bilan — {html.escape(mod_rapport.libelle_periode(mois))}</h1>",
                   selecteur]

        parties.append(
            "<div class='carte' style='display:flex;gap:10px;align-items:center;"
            "flex-wrap:wrap'>"
            f"<a class='bouton secondaire' style='text-decoration:none' "
            f"href='{url_for('rapport_mois', mois=mois, regenerer=1)}'>Régénérer"
            f"</a>"
            f"<a class='bouton secondaire' style='text-decoration:none' "
            f"href='{url_for('rapport_fichier', mois=mois)}' download>"
            f"Télécharger le HTML</a>"
            f"<a class='bouton secondaire' style='text-decoration:none' "
            f"href='{url_for('rapport_fichier_anonyme', mois=mois)}' download "
            f"title='Libellés remplacés par « Libellé masqué A, B… ». Montants, "
            f"dates et catégories conservés.'>Télécharger anonymisé</a>"
            "<span class='meta' style='margin:0;flex:1 1 280px'>Le rapport se régénère "
            "tout seul dès que tu valides de nouvelles opérations. "
            "La version <strong>anonymisée</strong>, à transmettre, remplace "
            "chaque libellé par « Libellé masqué A, B… ». "
            f"Fichiers dans <code>{html.escape(rapports_affiche)}</code>."
            "</span></div>")

        parties.append(bloc_evolution)
        parties.append(
            f"<iframe class='rapport' src='"
            f"{url_for('rapport_contenu', mois=mois)}' title='Rapport'></iframe>")

        return page(f"Bilan {mod_rapport.libelle_periode(mois)}", "".join(parties),
                    "rapport", attente)

    @app.route("/rapport/<mois>/contenu")
    def rapport_contenu(mois: str):
        _valider_mois(mois)
        anonyme = _anonymiser_par_defaut()
        c = conn()
        try:
            chemin = _rapport_a_jour(c, mois, anonyme)
            if chemin is None:
                chemin = mod_rapport.generer(c, config, mois, formats=("html", "md"),
                                             anonymiser=anonyme)["html"]
        finally:
            c.close()
        return Response(chemin.read_text(encoding="utf-8"), mimetype="text/html")

    @app.route("/rapport/<mois>/fichier")
    def rapport_fichier(mois: str):
        _valider_mois(mois)
        anonyme = _anonymiser_par_defaut()
        c = conn()
        try:
            chemin = _rapport_a_jour(c, mois, anonyme)
            if chemin is None:
                chemin = mod_rapport.generer(c, config, mois, formats=("html", "md"),
                                             anonymiser=anonyme)["html"]
        finally:
            c.close()
        return send_file(chemin, as_attachment=True,
                         download_name=f"bilan_{mois}.html")

    @app.route("/rapport/<mois>/fichier-anonyme")
    def rapport_fichier_anonyme(mois: str):
        """Bilan a transmettre : libelles remplaces par des pseudonymes.

        Toujours anonymise, quel que soit anonymiser_par_defaut : ce bouton ne
        doit jamais livrer de vrais libelles.
        """
        _valider_mois(mois)
        c = conn()
        try:
            chemin = _rapport_a_jour(c, mois, anonyme=True)
            if chemin is None:
                chemin = mod_rapport.generer(c, config, mois, formats=("html",),
                                             anonymiser=True)["html"]
        finally:
            c.close()
        return send_file(chemin, as_attachment=True,
                         download_name=f"bilan_{mois}_anonymise.html")

    return app


def port_occupe(host: str, port: int) -> bool:
    """Vrai si quelque chose ecoute deja sur ce port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as prise:
        prise.settimeout(0.4)
        return prise.connect_ex((host, port)) == 0


def lancer(config: Config, chemin_db: Path | None = None,
           ouvrir: bool | None = None, page_accueil: str = "/") -> None:
    """Demarre le serveur local (bloquant)."""
    parametres = config.web
    host = parametres.get("host", "127.0.0.1")
    port = int(parametres.get("port", 8765))
    if ouvrir is None:
        ouvrir = bool(parametres.get("ouvrir_navigateur", True))

    url = f"http://{host}:{port}{page_accueil}"

    # Double-clic sur le raccourci alors que BudgetBot tourne deja : on ouvre
    # simplement l'onglet au lieu de planter sur un port occupe.
    if port_occupe(host, port):
        print(f"\n  BudgetBot tourne déjà : {url}")
        print("  (ouverture de l'onglet, aucun second serveur démarré)\n")
        if ouvrir:
            webbrowser.open(url)
        return

    app = creer_app(config, chemin_db)

    print(f"\n  Interface locale : {url}")

    acces = config.acces_distant
    if acces.get("actif"):
        port_distant = int(acces.get("port", 8766))
        if port_occupe(host, port_distant):
            print(f"  /!\\ Port d'accès distant {port_distant} déjà occupé : "
                  f"accès via Tailscale indisponible.")
        else:
            from werkzeug.serving import make_server
            # Toujours sur 127.0.0.1 : seul tailscale serve (et cette machine)
            # peut l'atteindre.
            serveur = make_server(host, port_distant, app, threaded=True)
            app.config["PORT_DISTANT"] = port_distant
            threading.Thread(target=serveur.serve_forever, daemon=True,
                             name="acces-distant").start()
            qui = (", ".join(acces.get("utilisateurs_autorises") or [])
                   or "tout utilisateur de ton tailnet")
            print(f"  Accès Tailscale     : 127.0.0.1:{port_distant} "
                  f"(identité exigée : {qui})")
    else:
        print("  Accessible uniquement depuis cette machine.")
    print("  Pour arrêter : Ctrl+C, ou ferme simplement cette fenêtre.\n")

    if ouvrir:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()

    # debug=False : pas de rechargeur, pas de console interactive sur des
    # donnees bancaires.
    app.run(host=host, port=port, debug=False, use_reloader=False)
