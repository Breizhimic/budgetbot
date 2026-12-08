# BudgetBot

Catégorisation automatique de tes dépenses à partir d'un relevé bancaire CSV,
suivi de budget mensuel et alertes de dérive. **100 % local, 100 % gratuit.**

Aucune donnée ne quitte ta machine : pas d'appel réseau, pas d'API, pas de CDN.
Le seul serveur lancé est un Flask lié à `127.0.0.1`, et la configuration refuse
de démarrer si tu essaies de l'exposer ailleurs.

**Windows, macOS et Linux.** Le code est le même partout ; seuls changent les
raccourcis, le démarrage automatique et la gestion des processus
(`budgetbot/systeme.py`, `budgetbot/arriere_plan.py`, `outils/creer_raccourcis.py`) :

| | Windows | macOS | Linux |
|---|---|---|---|
| Raccourcis | `.lnk` (Bureau, dossier `Raccourcis`) | applications `.app` (`~/Applications`, dossier `Raccourcis`) | `.desktop` (menu des applications, dossier `Raccourcis`) |
| Démarrage de session | dossier Démarrage | LaunchAgent (`~/Library/LaunchAgents`) | autostart XDG (`~/.config/autostart`) |
| Port → processus | PowerShell | `lsof` | `/proc` |
| Messages sans console | boîte Windows | `osascript` | `zenity`, `kdialog` ou notification |
| Python | `.venv` ou Python embarqué du paquet | `.venv` créé par l'installation | `.venv` créé par l'installation |

La recette passe entièrement sous Windows (Python 3.11, pandas 3) et sous
Linux (Ubuntu 22.04, Python 3.10, pandas 2). Sous macOS, les fichiers produits
(application, LaunchAgent, icône) sont vérifiés par la recette, mais BudgetBot
n'a pas encore été essayé sur un vrai Mac.

---

## Démarrer

**BudgetBot démarre tout seul, sans fenêtre, à l'ouverture de ta session.**
Il n'y a rien à lancer : ouvre simplement l'interface.

| Raccourci (dossier `Raccourcis\`) | Effet |
|---|---|
| **BudgetBot** | ouvre l'interface dans le navigateur ; démarre BudgetBot s'il ne tourne pas |
| **Arrêter BudgetBot** | arrête BudgetBot (l'iPhone n'y a plus accès jusqu'au prochain démarrage) |

Copie-les où tu veux : Bureau, barre des tâches, menu Démarrer.

### Le démarrage automatique

C'est un simple raccourci dans le dossier **Démarrage** de ta session
(`shell:startup`) : aucun droit administrateur, rien dans le registre. Tu le vois,
et peux le désactiver d'un clic, dans *Gestionnaire des tâches › Applications de
démarrage*.

```bash
.venv\Scripts\python.exe outils\creer_raccourcis.py --demarrage
```
```bash
.venv\Scripts\python.exe outils\creer_raccourcis.py --retirer-demarrage
```

Sans fenêtre, les messages vont dans **`data\logs\budgetbot.log`** (1 Mo × 3
fichiers au plus). Il contient les adresses consultées et les erreurs, jamais de
libellé ni de montant. Si la configuration est invalide au démarrage, une boîte de
dialogue le signale.

`Arrêter BudgetBot` vérifie que le processus qui occupe le port est bien
BudgetBot avant de l'arrêter : un autre programme n'est jamais touché.

### Mode fenêtre (dépannage)

`Lancer BudgetBot.bat` démarre BudgetBot dans une fenêtre noire qui affiche tout
en direct ; la fermer l'arrête. Arrête d'abord le service si il tourne.

---

## Le flux, entièrement dans l'interface

Tout se fait depuis le navigateur, sans jamais revenir au terminal.

### 1. Importer

Onglet **Importer**. Tu choisis le CSV téléchargé depuis ta banque, tu cliques
*Analyser ce fichier*.

BudgetBot te montre alors un **aperçu** : le format qu'il a détecté (séparateur,
encodage, colonnes, format de date), combien de lignes sont nouvelles, combien
sont des doublons, comment il propose de les classer, et les premières lignes
en clair. **Rien n'est enregistré à ce stade.** Tu confirmes, ou tu annules.

Les fichiers déjà présents dans `data\incoming\` sont listés en dessous, avec un
bouton *Analyser* — pratique si tu y déposes tes relevés directement.

### 2. Trier et corriger

Onglet **Validation**. Une ligne par opération, groupées par commerçant.

Pour chacune : la date, le libellé brut, le montant, un **menu déroulant** avec
la catégorie proposée, et un badge indiquant d'où vient la proposition
(`appris`, `regle`, `ml`, ou `defaut` en rouge quand rien n'a été reconnu).

- Tu corriges ce qui est faux. Avec *Propager aux libellés identiques* coché
  (par défaut), corriger une ligne Carrefour corrige toutes les autres.
- Tu décoches les lignes à traiter plus tard, elles restent en attente.
- Une opération en double ou à ne pas compter : décoche sa case **Compter**
  (elle reste affichée, hors de tous les chiffres), ou **Supprimer**
  (récupérable dans le détail de sa catégorie).
- Tu cliques **Valider la sélection**.

Trois boutons pour aller vite : *Tout cocher*, *Seulement les lignes sûres
(≥ 75 %)*, *Tout décocher*.

### 3. Consulter le bilan

Onglet **Bilan** (et **Tableau de bord**). Totaux, alertes budgétaires,
graphiques, détail par catégorie, plus grosses dépenses (les plus gros montants
sortis de la période).

Trois échelles, choisies par les pastilles en haut de page :

| Vue | Budget comparé | Colonne de comparaison |
|---|---|---|
| **Un mois** | budget mensuel, avec projection de fin de mois | mois précédent |
| **Une année** | somme des budgets des mois couverts par tes données | **mêmes mois** de l'année précédente |
| **Depuis le début** | somme des budgets des mois couverts | — (moyenne mensuelle) |

Trois choix délibérés :

- Le budget d'une année additionne les budgets des mois **où tu as des données**,
  pas de 12 mois : une année dont les relevés commencent en mars ne doit pas
  paraître sous-dépensée.
- Chaque mois garde **le budget qui était en vigueur ce mois-là** (voir
  *Réglages*) : passer les voyages de 200 à 100 en 2027 ne change pas 2026.
- L'année sur année compare **à périmètre égal** : mars–septembre 2026 contre
  mars–septembre 2025, jamais contre une année 2025 complète.

Le rapport **se régénère tout seul** dès que les chiffres changent — nouvelle
validation, budget modifié. Le bouton *Télécharger le HTML* en sort un fichier
autonome, consultable hors ligne et partageable.

### Lire les totaux

Tous les montants réalisés suivent la convention d'un relevé bancaire :
**+ = argent entré, − = argent sorti**, pour toutes les catégories (colonne
*Réalisé*, comparaison, moyenne, tuiles, détail). Les **budgets**, les restes et
les jauges restent sans signe : ce sont des plafonds, pas des mouvements.

| Tuile | Signification |
|---|---|
| **Revenus** | catégories de type revenu, plus les entrées encore *À classer* (positif) |
| **Dépenses** | catégories de type dépense, remboursements déduits, plus les sorties encore *À classer* (négatif) |
| **Excédent / Déficit** | revenus + dépenses, montants signés. **Ce n'est pas le solde bancaire** |
| **Épargne** | hors excédent, comme sur ton relevé : **−** = argent placé, **+** = capital repris (retrait, rachat). Le gain d'un retrait n'y est pas : il est dans les revenus |

Sous les tuiles, BudgetBot affiche **l'argent réellement entré − sorti** sur tes
comptes importés, et l'écart avec l'excédent : l'épargne placée ou reprise, et
les virements internes sans contrepartie. L'égalité est exacte au centime :

```
argent réellement entré − sorti = excédent + épargne (capital) + virements internes
```

**L'épargne reste à toi.** Placer 3 500 € ne crée pas de déficit, les reprendre
n'est pas un revenu. Pour chaque catégorie d'épargne, BudgetBot rejoue
versements et retraits dans l'ordre des dates : un retrait reprend d'abord du
capital, et seule la part qui dépasse le capital restant est un **gain**, compté
dans les revenus du mois du retrait. Placer 3 500 puis retirer 4 000 : 500 de
gain. Retirer 2 000 : aucun gain, 1 500 restent placés. Le capital placé avant le
premier relevé se déclare dans *Réglages → Épargne déjà placée* (clé
`capital_initial` de la catégorie dans `personnalisation.yaml`) ; sans lui, le
retirer passerait pour un gain.

Les opérations *À classer* comptent en attendant d'être classées : une sortie
dans les dépenses, une entrée dans les revenus. Le tableau de bord dit combien il
en reste. Les opérations dont tu as décoché **Compter** sont hors de tout, y
compris de « l'argent réellement entré − sorti ».

Si un total te paraît faux, c'est presque toujours un classement : un virement
vers un de tes comptes rangé en *Divers* compte comme une dépense. Une catégorie
de type *Revenu* qui reçoit des sorties d'argent fait baisser tes revenus :
BudgetBot le signale en rouge sur le tableau de bord.

### Évolution par mois

Sous le tableau des catégories (et en tête du *Bilan*) : une courbe par catégorie,
mois par mois. Une catégorie est en couleur, les autres en gris ; les pastilles
choisissent laquelle, et l'échelle s'adapte à elle. L'axe suit le signe
bancaire, comme le reste : « −900 » = 900 € sortis. Touche ou survole le
graphique (ou utilise les flèches du clavier) : l'infobulle donne la **valeur
exacte** de chaque catégorie ce mois-là, et le total. Sur téléphone, la valeur
s'affiche dans un bandeau au-dessus du graphique, qui ne cache jamais la courbe ;
il se vide quand la page défile ou qu'on touche ailleurs. *Valeurs exactes, mois
par mois* déplie le même contenu en tableau.

Un mois sans aucune opération interrompt la courbe ; un mois isolé reste visible
sous forme de point. Le mois en cours est relié en pointillés et marqué
« (au 5) » : sa valeur n'est que partielle, ce n'est pas une chute.

Le graphique est dessiné sur place, sans bibliothèque ni ressource externe : il
fonctionne hors ligne, copie hors ligne comprise.

### Comparer deux périodes

Onglet **Comparer**, ou lien *Comparer avec…* sous les pastilles de période :
deux mois (ou deux années) côte à côte, par exemple juin 2026 et juillet 2026.
On y trouve les tuiles revenus, dépenses, épargne et excédent, puis chaque
catégorie, en graphique et en tableau. **Écart = B − A** en signe bancaire :
positif quand B te laisse plus d'argent (moins dépensé ou plus reçu).
*Inverser* échange A et B.

### Voir le détail d'une catégorie

Clique sur une catégorie (tableau, alertes, tuiles *Revenus* et *Épargne*,
nombre d'opérations dans *Réglages*) : toutes ses opérations sur la période, avec
leurs totaux. Chaque ligne se **reclasse** directement, validée ou non. La case
*Appliquer aussi aux autres opérations du même libellé* reclasse d'un coup tout
un commerçant ou un bénéficiaire. BudgetBot retient la correction pour les
prochains imports.

### 4. Les règles apprises

Onglet **Règles apprises** : ce que l'agent a retenu de tes corrections. Tu peux
en supprimer une devenue fausse, ou en ajouter une manuellement (« tout ce qui
contient SNCF → transport »).

### 5. Réglages

Onglet **Réglages**, sans toucher aux fichiers :

- **seuils d'alerte** : avertissement, alerte, projection de fin de mois ;
- **catégories** : nom, couleur, type, budget mensuel ;
- **à partir de quand** un budget modifié s'applique : ce mois-ci (par défaut),
  le mois prochain, janvier prochain, depuis janvier, ou *pour tous les mois,
  passés compris*. Les mois antérieurs gardent leur budget, et l'historique
  s'affiche sous le montant. Seuls les budgets dont tu changes la valeur sont
  concernés ;
- **nouvelle catégorie**, et suppression de celles que tu as créées.

Tout est écrit dans `config/personnalisation.yaml`, prioritaire sur
`config.yaml` — qui n'est jamais réécrit, ses commentaires restent intacts.
Chaque modification est validée avant d'être gardée : une saisie incohérente est
refusée avec un message, l'ancienne configuration reste active.

Supprimer une catégorie ne perd aucune transaction : les siennes repassent en
*À classer* et en validation. Les catégories de base (`config.yaml`) ne se
suppriment pas, mais se renomment ou perdent leur budget.

Toute modification — dans l'interface ou à la main dans un fichier — est prise en
compte **immédiatement**, bilans compris, sans redémarrer BudgetBot.

---

## Sur iPhone, via Tailscale

BudgetBot s'installe comme une application sur l'écran d'accueil (PWA). L'accès
passe par ton **tailnet Tailscale**, jamais par Internet.

### Comment c'est protégé

```
iPhone ──(Tailscale, chiffré)──► tailscale serve (HTTPS, tailnet uniquement)
                                      │  ajoute Tailscale-User-Login
                                      ▼
                          127.0.0.1:8766  ← port réservé, identité EXIGÉE
                          127.0.0.1:8765  ← navigateur du PC, sans contrôle
```

- BudgetBot n'écoute **toujours que sur 127.0.0.1**. Rien n'est exposé au réseau
  local ni à Internet.
- `tailscale serve` publie le port 8766 en HTTPS sur ton tailnet uniquement.
  **N'utilise jamais `tailscale funnel`**, qui l'ouvrirait à Internet.
- Sur ce port, chaque requête doit porter l'identité Tailscale d'un
  **utilisateur**. `tailscale serve` pose cet en-tête et supprime toute copie
  envoyée par le client : il est fiable. Un appareil **taggé** (un bot, un
  serveur) n'en reçoit pas et est refusé. Pour restreindre à ton seul compte,
  renseigne `acces_distant.utilisateurs_autorises` dans `config.yaml`.
- Le service worker ne met **jamais** en cache une page contenant tes chiffres :
  seulement la présentation (CSS, script, icônes) et une page « injoignable »
  vide de données. Les pages sont servies en `Cache-Control: no-store`.

### Mise en place automatique

```bash
.venv\Scripts\python.exe -m budgetbot mobile
```

La commande, ou un double-clic sur `Acces mobile.bat`, fait tout, étape par étape :

- elle vérifie que Tailscale est installé et connecté, et que HTTPS est activé ;
  sinon, elle ouvre la bonne page ;
- elle autorise **la seule identité Tailscale de ce PC** dans `acces_distant` ;
- elle publie le port distant avec `tailscale serve`, sur 443 si ce port est
  libre (adresse sans numéro de port), sinon sur le premier port libre à partir
  de 10000. Elle ne touche jamais une publication existante d'un autre service ;
- elle redémarre BudgetBot, vérifie l'adresse depuis le PC, puis ouvre la page
  **Sur ton téléphone** (`/mobile`, aussi accessible depuis Réglages) avec un
  **QR code à scanner**.

Le QR code est généré sans bibliothèque (`budgetbot/qr.py`, mode octet, niveau
M). Un lecteur indépendant (jsQR) l'a validé sur les versions 1 à 10. Autres
variantes : `mobile etat`, `mobile activer --simulation` (rien n'est modifié),
`mobile desactiver`.

### Copie hors ligne (facultative)

Réglage `mobile.copie_hors_ligne`, désactivé par défaut. Il se change dans
Réglages > Sur ton téléphone, ou se propose à la fin de `mobile`. Une fois
activé, le téléphone garde les dernières pages de consultation et les affiche,
datées et en lecture seule, quand le PC est injoignable.

Le serveur décide page par page avec l'en-tête `X-BudgetBot-Copie` :

| Valeur | Pages | Ce que fait le service worker |
|---|---|---|
| `oui` | tableau de bord, catégorie, bilan, contenu du bilan, comparaison | garde la page, datée |
| `non` | import, validation, réglages, règles, page mobile, toute action | ne garde rien |
| `purger` | toutes, quand le réglage est désactivé | efface la copie de l'appareil |

Au plus 30 pages sont gardées. Le cache de la copie survit aux mises à jour du
service worker ; celui de la présentation, non.

Hors ligne, une page gardée s'affiche avec un bandeau daté et des formulaires
inactifs. Une page jamais gardée affiche « injoignable », avec la liste des pages
consultables.

```bash
.venv\Scripts\python.exe tests\essai_hors_ligne.py
```

Cette commande fait tourner le **vrai** service worker dans Node.js, face à un
BudgetBot jetable. Elle couvre 15 cas : garder, afficher hors ligne, limiter,
effacer. La recette la lance aussi si Node.js est présent.

### Mise en place à la main

1. Dans `config.yaml`, section `acces_distant`, passe `actif: true`, puis relance
   BudgetBot.
2. Publie le port sur ton tailnet (le port HTTPS 10000 évite ceux déjà utilisés) :

   ```bash
   tailscale serve --bg --https=10000 http://127.0.0.1:8766
   ```

3. Sur l'iPhone, Tailscale connecté, ouvre dans **Safari**
   `https://<ta-machine>.<ton-tailnet>.ts.net:10000`, puis
   *Partager* → **Sur l'écran d'accueil**.

Pour retirer l'accès : `tailscale serve --https=10000 off`.

**Le PC doit être allumé et ta session ouverte** (BudgetBot démarre avec elle) :
l'iPhone consulte le PC, il ne stocke pas tes données. Sinon, l'application
affiche une page « injoignable ». La publication `tailscale serve` persiste après
un redémarrage.

---

## Sauvegarde, changer d'ordinateur, plusieurs ordinateurs

**Sauvegarde.** *Réglages › Télécharger une sauvegarde* (ou
`python -m budgetbot sauvegarder`) produit un seul fichier
`budgetbot-sauvegarde-AAAA-MM-JJ.zip` : la base (copie cohérente par l'API de
sauvegarde de SQLite), `personnalisation.yaml` et les relevés importés, avec un
`sauvegarde.json` qui les décrit. Ni bilans ni classifieur : ils se refont. Ni
l'accès depuis le téléphone : il dépend de l'ordinateur.

**Changer d'ordinateur, même de système.** Le fichier est le même sous Windows,
macOS et Linux. Sur le nouvel ordinateur, l'installation demande « Tu viens d'un
autre ordinateur ? » (glisser le fichier dans la fenêtre), ou *Réglages ›
Restaurer une sauvegarde*, ou `python -m budgetbot restaurer <fichier>`. La
restauration vérifie le fichier (format, intégrité SQLite, réglages valides pour
cette configuration, aucun chemin hors du dossier des relevés), refuse de
remplacer des opérations existantes sans `--remplacer` (case à cocher dans
l'interface), et garde alors l'état d'avant dans `data/sauvegardes/`. Le
classifieur est réentraîné. Testé : sauvegarde faite sous Windows, restaurée
sous Linux.

**Plusieurs ordinateurs.** Pas de synchronisation entre deux copies : deux bases
qui reçoivent chacune des imports et des corrections divergent, et un dossier
`data` dans Dropbox, OneDrive ou iCloud enverrait les opérations à un tiers et
peut corrompre SQLite si BudgetBot tourne des deux côtés. BudgetBot reste sur
**un** ordinateur ; les autres (portable, téléphone) l'ouvrent par Tailscale, à
la même adresse que le téléphone (voir *Sur iPhone, via Tailscale*). Un
ordinateur avec Tailscale et le même compte est accepté comme le téléphone.

---

## Plusieurs personnes sur la même machine

Chaque personne a **son propre profil** : une instance BudgetBot complète, avec
sa base, ses catégories, ses budgets, ses relevés, ses rapports, ses ports et sa
liste d'identités Tailscale autorisées. Rien n'est partagé.

```
profils/marie/config/config.yaml          ports, accès distant
profils/marie/config/rules.yaml           règles de catégorisation
profils/marie/config/personnalisation.yaml  écrit par l'onglet Réglages
profils/marie/data/budgetbot.db           ses transactions
profils/marie/data/incoming/              ses relevés déposés
profils/marie/data/reports/  models/  logs/
```

Le cloisonnement vient du **système de fichiers et de ports distincts**, pas d'un
filtre dans le code : aucune requête ne peut mélanger deux profils, même en cas
de bug dans une page. Ton profil (le « principal ») reste à la racine, inchangé.

### Créer un profil

```bash
.venv\Scripts\python.exe -m budgetbot profil creer "Marie" --tailscale marie@github
```

La commande choisit des ports libres (8775/8776 pour le premier profil, puis
8785/8786…), copie `config.yaml` en ne changeant que ces ports et l'accès distant
(tous les commentaires sont conservés), crée une base vide, vérifie que le tout
se charge, puis affiche les commandes suivantes, adresse du tailnet comprise.

Les ports déjà publiés par `tailscale serve` (lus avec `tailscale serve status
--json`) et les ports locaux vers lesquels ils renvoient sont **écartés**, même
si le service concerné est arrêté : `tailscale serve --https=N` sur un port déjà
publié remplacerait la publication d'un autre bot.

- **Sans `--tailscale`**, l'accès distant du profil est **désactivé**. Une liste
  vide voudrait dire « tout utilisateur du tailnet », soit l'inverse du
  cloisonnement voulu.
- `--tailscale` se répète pour autoriser plusieurs identités.
- Un profil existant n'est jamais écrasé : la création est refusée.

### Faire tourner un profil

Toutes les commandes acceptent `--profil` :

```bash
.venv\Scripts\python.exe -m budgetbot --profil marie ouvrir
```

Raccourcis et démarrage automatique à l'ouverture de ta session Windows, comme
pour ton profil :

```bash
.venv\Scripts\python.exe outils\creer_raccourcis.py --profil marie --demarrage
```

Chaque profil a sa propre entrée de démarrage : en retirer une
(`--retirer-demarrage`) ne touche jamais les autres.

Publier le profil sur ton tailnet (une fois, la commande exacte est affichée à la
création) :

```bash
tailscale serve --bg --https=10001 http://127.0.0.1:8776
```

### Qui voit quoi

| Accès | Ton profil | Profil de Marie |
|---|---|---|
| Ton identité Tailscale | oui | **refusé** (403) |
| Identité de Marie | **refusé** (403) | oui |
| Navigateur de ce PC (127.0.0.1) | oui | oui |

La dernière ligne est la limite du modèle : **toi, sur ce PC, tu peux tout ouvrir**
— les profils sont étanches entre eux, pas vis-à-vis de l'administrateur de la
machine. La notice remise aux autres utilisateurs le dit clairement.

La personne doit être **utilisatrice de ton tailnet** (console d'administration
Tailscale → *Users* → *Invite users*) : c'est ce qui lui donne une identité que
`tailscale serve` transmet à BudgetBot. Vérifie le nombre d'utilisateurs inclus
dans ton offre Tailscale.

### Lister, mettre de côté

```bash
.venv\Scripts\python.exe -m budgetbot profil --detail
.venv\Scripts\python.exe -m budgetbot profil supprimer marie --confirmer
```

`supprimer` **renomme** le dossier en `marie.mis-de-cote-AAAAMMJJ-HHMM` au lieu
de l'effacer, et refuse tant que le profil tourne. Supprime ce dossier à la main
quand tu es sûr.

### La notice pour les autres utilisateurs

[docs/NOTICE-UTILISATEUR.md](NOTICE-UTILISATEUR.md) : rejoindre le tailnet,
installer BudgetBot sur l'écran d'accueil, exporter le CSV de sa banque,
importer, valider, lire le tableau de bord. Version imprimable :
[docs/NOTICE-UTILISATEUR.pdf](NOTICE-UTILISATEUR.pdf), tableau à remplir à la
main.

Pour une version **déjà remplie** pour une personne (prénom, adresse, identité,
nom du tailnet, contact) :

```bash
.venv\Scripts\python.exe outils\notice_pdf.py --profil marie --aide "Ton prénom, ton numéro"
```

Le PDF est imprimé par Edge (ou Chrome) sans fenêtre, avec un profil de
navigateur jetable, depuis une page locale sans aucune ressource distante. Il
est rangé dans `profils/marie/` : il contient des informations personnelles, et
ce dossier est exclu de Git. Source unique : le fichier Markdown ci-dessus.

---

## Donner BudgetBot à quelqu'un (paquet autonome)

Plutôt qu'un profil sur ta machine, la personne peut faire tourner **sa propre
copie chez elle** : ses données ne passent alors jamais par ton PC, et tu n'y as
pas accès.

```bash
.venv\Scripts\python.exe outils\creer_paquet.py
```

Le script produit trois archives dans `dist\`, plus `README.pdf` (installation pas
à pas pour les trois systèmes, généré depuis `docs/INSTALLATION.md`) :

| Archive | Contenu | Chez la personne |
|---|---|---|
| `BudgetBot-Windows-AAAA-MM-JJ.zip` (100 Mo, 290 Mo extrait) | code, configuration **par défaut**, **Python 3.11 complet avec ses bibliothèques** copié du `.venv` (sans tests, Tk ni pip) | extraire, double-clic sur `Installer BudgetBot.bat` ; ni Python ni Internet |
| `BudgetBot-macOS-AAAA-MM-JJ.zip` (0,3 Mo) | code, configuration par défaut, `Installer BudgetBot.command`, `Lancer BudgetBot.command`, `Acces mobile.command` | Python 3.10+ ; double-clic sur `Installer BudgetBot.command` |
| `BudgetBot-Linux-AAAA-MM-JJ.tar.gz` (0,3 Mo) | code, configuration par défaut, `installer.sh`, `lancer.sh`, `acces-mobile.sh` | Python 3.10+ ; `./installer.sh` |

Sur macOS et Linux, `outils/installer.sh` trouve un Python 3.10 ou plus récent,
crée `.venv` dans le dossier (sans `sudo` : si `python3-venv` manque, environnement
sans pip puis `get-pip` officiel), et télécharge une fois les bibliothèques depuis
PyPI aux **versions exactes du paquet Windows** (`requirements-verrouille.txt`,
généré depuis le `.venv`). Si l'une manque pour ce Python, il se rabat sur
`requirements.txt`. Sous macOS, il lève la quarantaine du dossier (`xattr`) pour
que les `.command` s'ouvrent ensuite d'un double-clic : le **premier** lancement,
lui, passe par le Terminal (`bash` puis glisser le fichier), car macOS refuse le
double-clic sur un fichier reçu par Internet, parfois en le disant « endommagé »
(aucun contournement gratuit : signer et notariser exige un compte développeur
Apple payant). `SI LE MAC BLOQUE - A LIRE.txt`, à la racine du paquet, l'explique.
L'installateur refuse par défaut un dossier synchronisé avec OneDrive, iCloud,
Dropbox ou Google Drive : les opérations y partiraient. Les droits Unix
(scripts exécutables) sont écrits dans le zip et le tar.gz.

L'installateur commun (`outils/installer.py`) crée les raccourcis, propose le
démarrage automatique, reprend une ancienne version ou une sauvegarde, et ouvre
BudgetBot. Pour le téléphone, **Acces mobile** active l'accès par Tailscale sur
**son** compte, avec un QR code à scanner ; son ordinateur doit alors rester
allumé.

```bash
.venv\Scripts\python.exe outils\creer_paquet.py --cible linux
```

**Jamais dans le zip** : base, relevés, rapports, modèle, journaux,
`personnalisation.yaml`, profils, raccourcis, ton identité Tailscale (accès
distant désactivé, liste d'identités vide). Le script le vérifie avant de zipper
et **refuse le paquet** au moindre élément trouvé. Il contrôle les fichiers
interdits, les identités de cette machine (Tailscale, chemins de ta session) et
les libellés de tes propres opérations. Il ne les affiche jamais en clair.

Avant de produire le zip Windows, il démarre le Python embarqué dans un
environnement vidé de toute trace de ton Python, pour prouver qu'il trouve tout
dans le paquet.

Limites :

- Windows 10/11 64 bits, macOS 11 ou plus récent, Linux avec Python 3.10 ou plus
  récent et un bureau compatible XDG (GNOME, KDE, Xfce, Cinnamon…).
- Pas de téléchargement automatique : pour une nouvelle version, envoie un
  nouveau zip. La personne l'extrait à côté de l'ancien et lance **Installer
  BudgetBot** : il retrouve l'ancienne installation (raccourcis du Bureau et du
  Démarrage, ou dossier voisin), l'arrête, et reprend la base, le reste du
  dossier `data`, `config\personnalisation.yaml` et, dans `config.yaml`, l'accès
  depuis le téléphone et les ports (`budgetbot/mise_a_jour.py`). L'ancien
  dossier n'est pas modifié ; une base qui contient déjà des opérations n'est
  jamais écrasée. `--ancienne-version DOSSIER` désigne l'ancienne installation
  sans question, `--ancienne-version non` désactive la reprise.

---

## Installation (une seule fois)

Déjà faite sur cette machine. Pour repartir de zéro ailleurs :

```bash
cd budgetbot
```
```bash
python -m venv .venv
```
```bash
.venv\Scripts\python.exe -m pip install -r requirements.txt
```
```bash
.venv\Scripts\python.exe outils\creer_raccourcis.py
```

Sur macOS ou Linux, depuis le dossier du projet : `bash outils/installer.sh`
(crée `.venv`, installe les bibliothèques, puis les raccourcis), ou à la main
`python3 -m venv .venv`, `.venv/bin/python -m pip install -r requirements.txt`,
`.venv/bin/python outils/creer_raccourcis.py`.

`scikit-learn` est **optionnel**. Sans lui, BudgetBot fonctionne avec les règles
et l'apprentissage par corrections ; il te le signale simplement au démarrage.

### Essayer sans ton vrai relevé

```bash
.venv\Scripts\python.exe -m budgetbot demo
```

Génère `data\incoming\exemple_releve.csv` : 4 mois de données entièrement
synthétiques, dans un format volontairement pénible (latin-1, `;`, lignes de
garde avant l'en-tête, colonnes Débit/Crédit séparées, virgule décimale) pour
éprouver la détection automatique. Les montants sont calés sur les budgets de
`config.yaml` pour que le premier bilan montre un vrai éventail de statuts.

---

## Architecture

```
CSV banque ──► ingestion.py ──► SQLite (statut : à valider)
                  détection auto : encodage, séparateur, ligne d'en-tête,
                  rôle des colonnes, format de date, séparateur décimal
                  + dédoublonnage par empreinte de transaction
                       │
                       ▼
               categorisation.py — cascade de décision :
                   1. règle APPRISE sur signature exacte     confiance 1.00
                   2. règle APPRISE « contient »             confiance 0.95
                   3. règle de config/rules.yaml             confiance 0.90
                   4. classifieur scikit-learn (optionnel)   confiance = proba
                   5. rien ne correspond → « à classer »     confiance 0.00
                       │
                       ▼
               web.py — import, validation humaine, bilan, sur 127.0.0.1
                   propagation automatique par commerçant
                       │
                       ▼
               apprentissage.py — corrections → règles durables
                   + réentraînement du classifieur
                       │
                       ▼
               budget.py — agrégats mensuels, seuils, projection, tendances
                       │
                       ▼
               rapport.py — Markdown + HTML autonome (PNG en base64)
```

| Fichier | Rôle |
|---|---|
| `budgetbot/ingestion.py` | lecture CSV auto-adaptative |
| `budgetbot/normalisation.py` | nettoyage des libellés, signature commerçant, masquage |
| `budgetbot/categorisation.py` | moteur de décision |
| `budgetbot/apprentissage.py` | mémoire des corrections + classifieur |
| `budgetbot/budget.py` | budgets, seuils, alertes, tendances |
| `budgetbot/rapport.py` | rapports et graphiques |
| `budgetbot/web.py` | interface locale, PWA, accès Tailscale |
| `budgetbot/reglages.py` | modifications de configuration depuis l'interface |
| `budgetbot/virements_internes.py` | appariement des virements entre tes comptes |
| `budgetbot/icone.py` | icône de l'application, dessinée à la volée |
| `budgetbot/stockage.py` | schéma et accès SQLite |
| `budgetbot/arriere_plan.py` | service sans fenêtre, journal, arrêt sécurisé |
| `budgetbot/systeme.py` | Windows, macOS ou Linux : emplacements des raccourcis, Python du projet |
| `budgetbot/sauvegarde.py` | sauvegarde en un fichier, restauration sur un autre ordinateur |
| `budgetbot/mise_a_jour.py` | reprise d'une ancienne installation par l'installateur |
| `outils/creer_raccourcis.py` | icône, raccourcis et démarrage de session (Windows, macOS, Linux) |
| `outils/installer.py`, `outils/installer.sh` | installation (environnement Python sur macOS et Linux) |

---

## Configuration

### `config/config.yaml`

C'est ici que tu ajustes **tes budgets** — les valeurs livrées sont des
placeholders. Également : seuils d'alerte, catégories, forçage du format CSV,
options de rapport et du serveur local.

```yaml
budgets:
  alimentation: 450     # remplace par les tiens
  logement: 900
```

```yaml
alertes:
  seuil_warning: 0.80   # 80 % du budget  -> avertissement
  seuil_alerte: 1.00    # 100 % et plus   -> alerte
```

Modifier un budget suffit : le bilan se régénère automatiquement à l'affichage
suivant, sans commande à lancer.

> **Épargne :** pour une catégorie de `type: epargne`, le budget est un
> **objectif à atteindre**, pas un plafond. Les seuils sont inversés : être à
> 100 % de sa cible d'épargne est un succès, être à 40 % déclenche l'alerte.
> L'épargne reste hors de l'excédent : seul le gain d'un retrait compte (voir
> *Lire les totaux*).

### Virements entre tes comptes

Un virement de Boursobank vers Revolut apparaît deux fois : −X d'un côté, +X de
l'autre. Compté tel quel, il gonflerait **à la fois** tes dépenses et tes revenus.

La catégorie **Virement interne** (`type: transfert`) est exclue de tous les
totaux, budgets, graphiques et du classement des plus grosses dépenses. À chaque
import, BudgetBot la **propose automatiquement** quand il trouve :

- deux montants exactement opposés, au centime ;
- sur **deux comptes différents** (−X puis +X sur le même compte est un
  remboursement) ;
- à 4 jours d'écart au plus, et d'au moins 10 € ;
- sur des lignes qu'aucune règle n'a su classer.

Une règle de config, une règle apprise ou une ligne déjà validée n'est jamais
écrasée. Réglages dans `config.yaml` › `categorisation` › `virements_internes`.

### `config/rules.yaml`

Les règles de catégorisation par mots-clés, avec priorités. Ajouter une
catégorie = deux lignes dans `config.yaml` (`categories` + `budgets`) et un bloc
ici. Un exemple commenté est fourni en fin de fichier.

### Formats de banque gérés

Le parseur ne suppose rien du format. Trois familles sont testées :

**Banques françaises classiques** — `;`, latin-1, lignes de garde avant
l'en-tête, colonnes Débit/Crédit séparées, virgule décimale, dates JJ/MM/AAAA.

**Boursobank** — `;`, deux colonnes de date (`Date Opération`, `Date Valeur`)
et **deux colonnes nommées `Solde`** : l'une est le montant de l'opération,
l'autre le solde courant. BudgetBot les distingue par leur relation (le solde
est le cumul des montants), que le relevé soit trié du plus ancien au plus
récent ou l'inverse. `Date Valeur` n'est jamais prise pour un montant.

Si deux colonnes numériques restent indiscernables, l'import **s'arrête** et
te demande laquelle choisir, plutôt que de deviner et produire des chiffres
faux en silence.

**Néobanques (Revolut, N26, Wise)** — `,`, UTF-8, montant signé, dates ISO avec
heure, plus quatre colonnes qui n'existent pas ailleurs et que BudgetBot traite
spécifiquement :

| Colonne | Traitement |
|---|---|
| `State` | Les lignes `PENDING`, `REVERTED`, `DECLINED`, `FAILED`, `CANCELLED` sont **écartées** : un paiement annulé ou refusé n'est pas une dépense. Une opération en attente reviendra dans un prochain export une fois confirmée. |
| `Fee` | **Ajouté** au montant. Un retrait de 50 € avec 1,50 € de frais coûte 51,50 €. |
| `Currency` | Si le fichier mélange plusieurs devises, seules les lignes dans `general.devise` sont importées, et c'est signalé. Additionner des euros et des dollars n'aurait aucun sens. |
| `Type` | **Ignoré.** Il vaut `CARD_PAYMENT` / `TOPUP` / `ATM`, pas débit/crédit — s'en servir pour déduire le signe inverserait des montants au hasard. |

La date retenue est `Started Date` (quand tu as dépensé), pas `Completed Date`.

Les libellés Revolut sont en anglais et propres (`Carrefour`, `Netflix`,
`Cash withdrawal`) : les règles couvrent les deux langues. Deux cas restent à
ta main la première fois, puis sont appris :

- `Payment from <employeur>` — trop générique pour une règle, corrige-le une fois.
- `Exchanged to USD` — un change entre tes propres poches n'est pas une dépense.
  Il tombe volontairement dans *À classer* pour que tu décides.

**Relevés PDF :** non gérés, et ce n'est pas prévu. Si ta banque n'exporte qu'en
PDF (c'est le cas de Boursobank), cherche l'export CSV/Excel dans l'espace
client — la plupart le proposent à côté du relevé PDF.

### Si la détection CSV se trompe

L'écran d'import affiche toujours ce qu'il a compris avant que tu confirmes. En
cas d'erreur, décommente ce qu'il faut dans `csv_mapping` :

```yaml
csv_mapping:
  separateur: ";"
  encodage: "latin-1"
  ligne_entete: 5
  format_date: "%d/%m/%Y"
  inverser_signe: true      # si ton relevé liste les dépenses en positif
  colonnes:
    date: "Date operation"
    libelle: "Libelle"
    debit: "Debit"
    credit: "Credit"
```

---

## Comment l'agent apprend

Le libellé brut est réduit à une **signature** : préfixes bancaires, dates,
numéros de carte et références sont retirés.

```
"CB CARREFOUR MARKET 12/03 CARTE 4979"  ──►  "CARREFOUR MARKET"
"PAIEMENT CB CARREFOUR MARKET 28/04"    ──►  "CARREFOUR MARKET"
```

Quand tu recatégorises une transaction, BudgetBot enregistre
`signature → catégorie`. Le même commerçant sera classé correctement dans tous
les relevés suivants, quelle que soit la date ou la référence accolée.

Deux niveaux complémentaires :

- **Règle apprise** — déterministe, immédiate, lisible, révocable. C'est le
  mécanisme principal, visible dans l'onglet *Règles apprises*.
- **Classifieur** (optionnel) — généralise aux libellés jamais vus, en apprenant
  la forme des mots. S'active tout seul une fois assez d'historique validé
  (40 transactions et 3 catégories par défaut). Pour le réinitialiser, supprime
  `data\models\*.joblib` : il se réentraîne à la prochaine validation.

---

## Ligne de commande (optionnelle)

L'interface suffit à tout faire. La CLI reste disponible pour scripter :

| Commande | Ce qu'elle fait |
|---|---|
| `importer <fichier.csv>` | lit, catégorise, enregistre. `--simulation`, `--compte`, `--forcer` |
| `valider` | ouvre l'interface de validation. `--sans-navigateur` |
| `web` | ouvre l'interface dans une console, même sans rien en attente |
| `ouvrir` | ouvre l'interface, démarre le service en arrière-plan si besoin |
| `service` | serveur sans fenêtre, journal dans `data\logs\` (démarrage de session) |
| `arreter` | arrête le service |
| `rapport` | génère le rapport. `--periode AAAA-MM`, `AAAA` ou `tout`, `--format`, `--anonymiser`, `--ouvrir` |
| `etat` | résumé de la base et des budgets. `--reentrainer` |
| `regles` | liste / ajoute / supprime les règles apprises |
| `demo` | génère un relevé d'exemple synthétique |
| `sauvegarder` | tout dans un fichier `.zip` (opérations, règles, réglages, relevés). `--sortie` |
| `restaurer <fichier.zip>` | reprend une sauvegarde, d'un autre ordinateur ou système. `--remplacer` |
| `reinitialiser` | vide la base : transactions, rapports, modèle. Garde les règles apprises. `--tout` efface aussi règles et corrections. `--oui` sans confirmation |

`reinitialiser` efface ce que BudgetBot a produit, **jamais ce que tu lui as
donné** : les CSV de `data\incoming\` ne sont pas touchés, tu peux toujours
réimporter. Une copie de la base est gardée dans
`data\budgetbot.db.avant-reinitialisation`. Ferme l'interface avant de lancer
la commande, elle refuse sinon.

```bash
cd budgetbot && .venv\Scripts\python.exe -m budgetbot reinitialiser
```

Options globales : `--config`, `--regles`, `--db` pour pointer ailleurs.

---

## Vérifier que tout tient encore

```bash
.venv\Scripts\python.exe tests\recette.py
```

Plus de 500 vérifications de bout en bout sur une base jetable (le nombre exact
varie avec le jour du mois et le système) : normalisation des
libellés, parsing des montants, dédoublonnage, apprentissage, seuils, projection,
rapports, formats de banque (français, Boursobank, néobanque), import web,
fraîcheur du cache, interface, profils, bilan anonymisé, paquet autonome,
budgets datés, graphique d'évolution, comparaison de périodes, dates impossibles,
formulaires venus d'un autre site, reprise d'une ancienne version, QR code,
accès mobile, copie hors ligne, raccourcis macOS et Linux, paquets des trois
systèmes, sauvegarde et restauration. Elle tourne aussi sous macOS et Linux :
`.venv/bin/python tests/recette.py`.

Avant de donner un paquet : `tests/essai_paquet_windows.py <zip>` et
`tests/essai_paquet_linux.sh <tar.gz>` l'installent comme chez la personne
(dossier jetable, ports d'essai), arrêtent une instance en marche, et relancent la
recette avec le Python du paquet. Le Mac reste à essayer sur une vraie machine. Ta vraie base et le vrai dossier
`profils/` ne sont jamais touchés. Utile après avoir modifié `rules.yaml` ou tes budgets.

---

## Vie privée

- **Aucun appel réseau vers l'extérieur.** Le projet n'utilise aucun client HTTP
  tiers ; la seule requête qu'il émet, `mobile activer`, vérifie ta propre
  adresse Tailscale. Les graphiques sont rendus par matplotlib en local, le
  rapport HTML embarque ses images en base64 et ne charge aucune police ni
  script distant. Sur macOS et Linux, l'installation télécharge une fois les
  bibliothèques depuis PyPI, avant tout import : aucune donnée ne part.
- **Serveur local uniquement.** `web.host` doit valoir `127.0.0.1` : toute autre
  valeur fait échouer le démarrage avec un message explicite.
- **Formulaires d'un autre site refusés.** Une page piégée ouverte dans le même
  navigateur ne peut rien modifier dans BudgetBot : un envoi qui ne vient pas
  d'une page de BudgetBot est refusé (en-tête `Sec-Fetch-Site`, posé par le
  navigateur lui-même, que la page ne peut pas falsifier).
- **Logs masqués.** Les aperçus affichés par la CLI passent par `masquer()` :
  `"CB CARREFOUR MARKET PARIS"` devient `"CAR*** MAR*** [#7f3a]"`. L'écran
  d'import, lui, montre les vrais libellés — c'est toi devant ton écran, et
  c'est tout l'intérêt du contrôle.
- **Rapport partageable.** Bouton **Télécharger anonymisé** de l'onglet Bilan
  (ou `rapport --anonymiser`) : chaque libellé devient « Libellé masqué A, B… »,
  une lettre par commerçant. Rien n'est tiré du libellé d'origine — ni préfixe,
  ni empreinte —, contrairement à `masquer()` des logs, qui garde 3 lettres par
  mot et livrerait le début du nom d'un proche dans un virement. La version
  anonymisée a son propre fichier (`rapport_<période>_anonyme.html`) : elle ne
  peut ni remplacer le bilan affiché, ni être servie à sa place.
- **Aucune IA, aucun modèle de langage.** La catégorisation repose sur des
  règles et, en secours, sur une régression logistique scikit-learn entraînée
  sur la machine, à partir des seules opérations validées du profil concerné.
  Pas d'Ollama, pas de LLM local ni distant.
- **Profils étanches.** Chaque personne a sa base, son dossier de dépôt, ses
  rapports et son modèle : rien n'est appris sur les opérations d'un autre.
- **Rien n'est versionné.** Le `.gitignore` exclut la base (y compris ses
  fichiers `-wal`/`-shm` et ses copies de secours), les relevés, les
  rapports, les modèles et le dossier `profils/`.

---

## Détails qui peuvent surprendre

- **Convention de signe :** en base, un montant négatif est une dépense. Un
  remboursement (montant positif dans une catégorie de dépense) vient en
  déduction du réalisé, ce qui est le comportement attendu.
- **Projection de fin de mois :** elle ne se contente pas d'une règle de trois
  sur les jours écoulés. Les **charges fixes** (commerçant présent dans au moins
  2 des 3 mois précédents, jamais plus d'une fois par mois : loyer, abonnements,
  assurance) sont comptées une seule fois ; seules les dépenses variables sont
  extrapolées. Sans cette distinction, un loyer déjà prélevé le 5 serait compté
  trois fois au 10 du mois. Le dénominateur est la période réellement couverte
  par les données, pas la date du jour. Rien n'est projeté avant le 7ᵉ jour.
- **Cache du bilan :** un rapport est conservé sur disque et resservi tel quel,
  mais il est invalidé dès que les transactions du mois, la configuration **ou
  le code** changent. Un calcul corrigé se voit donc immédiatement.
- **Dédoublonnage :** l'identifiant d'une transaction combine compte, date,
  montant, signature et un rang d'occurrence. Réimporter le même fichier ne crée
  aucun doublon ; deux cafés identiques le même jour restent deux transactions.
- **Mois sans données :** ils sont absents des graphiques de tendance, et non
  tracés à zéro — sinon la courbe montrerait une chute fictive.
- **Compter ou non, supprimer :** chaque opération a un état (colonne `exclue` :
  0 comptée, 1 non comptée, 2 supprimée), réglé sur la page Validation ou dans
  le détail de sa catégorie.
  Toute somme lit la vue SQL `comptees`, toute liste la vue `visibles` : une non
  comptée reste affichée (grisée) mais sort de tous les chiffres, une supprimée
  sort aussi des listes. Elle reste en base, sinon réimporter le même relevé la
  ferait revenir ; elle se restaure en bas de la page. Les bases antérieures
  reçoivent la colonne à l'ouverture, tout y reste compté.
- **Date impossible :** une opération datée hors des années 1900 à 2999
  (« 31/12/9999 », importée par une ancienne version) n'entre dans aucune
  période. Le tableau de bord la signale, avec un bouton pour la supprimer ;
  l'import actuel écarte ces dates et le dit.
- **Le modèle est lié à sa base :** avec `--db autre.db`, le classifieur associé
  est `classifieur_autre.joblib`. Un modèle appris sur une base ne s'applique
  jamais à une autre.
- **Graphiques :** la palette catégorielle est vérifiée pour les daltonismes
  protan / deutan / tritan sur fond clair et sur fond sombre, et chaque couleur
  est systématiquement doublée d'un libellé. Les couleurs de statut
  (vert / orange / rouge) sont réservées et ne servent jamais à identifier une
  catégorie.
