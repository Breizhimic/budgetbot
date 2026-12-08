# BudgetBot — installation et prise en main

BudgetBot range automatiquement tes dépenses à partir des relevés de ta banque et
te prévient quand tu t'approches de ton budget. Il fonctionne **entièrement sur ton
ordinateur**, sous Windows, sur Mac ou sous Linux : pas de compte à créer, pas
d'abonnement, pas d'intelligence artificielle, et tes données ne quittent jamais
ton ordinateur.

---

## Quel fichier prendre

| Ton ordinateur | Fichier | Internet pendant l'installation |
|---|---|---|
| **Windows 10 ou 11** | `BudgetBot-Windows-….zip` | Non : tout est dans le fichier (environ **{TAILLE}** une fois extrait). |
| **Mac** (macOS 11 ou plus récent) | `BudgetBot-macOS-….zip` | Oui, une fois (voir ci-dessous). |
| **Linux** (Ubuntu, Debian, Mint, Fedora…) | `BudgetBot-Linux-….tar.gz` | Oui, une fois (voir ci-dessous). |

Sur Mac et sous Linux, BudgetBot utilise le Python de l'ordinateur. Pendant
l'installation, il télécharge **une seule fois** ses bibliothèques gratuites
(pandas, matplotlib…, environ 150 Mo) depuis PyPI, le dépôt officiel de Python.
Aucune de tes données n'est envoyée : rien n'a encore été importé à ce moment-là.
Ensuite, BudgetBot fonctionne sans Internet. Compte environ 500 Mo d'espace libre.

Facultatif : un téléphone, pour consulter BudgetBot hors de ton ordinateur (voir
plus bas).

## Installer sur Windows (5 minutes, une seule fois)

1. **Débloque le fichier .zip.** Clic droit sur le fichier zip, puis *Propriétés*.
   En bas de l'onglet *Général*, coche **Débloquer**, puis *OK*. Cela évite des
   avertissements de Windows à l'étape 3. Si la case n'apparaît pas, passe à la
   suite.
2. **Extrais-le.** Clic droit sur le fichier zip, puis **Extraire tout…**. Choisis
   ton dossier personnel (`C:\Users\ton-nom`), puis *Extraire*. Évite *Documents* et
   le *Bureau* s'ils sont synchronisés avec OneDrive : tes opérations partiraient en
   ligne (l'installation te préviendra). Important : BudgetBot ne fonctionne pas
   depuis l'intérieur du zip, il faut l'extraire.
3. Ouvre le dossier **BudgetBot** extrait, puis double-clique sur **Installer
   BudgetBot**.
4. Une fenêtre noire s'ouvre et te pose une ou deux questions (voir *Les questions
   de l'installation*, plus bas). Tape ta réponse, puis Entrée.
5. C'est fini. BudgetBot s'ouvre dans ton navigateur, et un raccourci **BudgetBot**
   apparaît sur ton Bureau.

> Si Windows affiche « Windows a protégé votre ordinateur », clique sur
> *Informations complémentaires*, puis sur *Exécuter quand même*. Ce message
> s'affiche pour tout programme qui n'a pas été acheté dans une boutique ;
> BudgetBot n'installe rien en dehors de son dossier.

## Installer sur Mac (10 minutes, une seule fois)

1. **Python.** Il faut Python 3.10 ou plus récent. S'il manque, l'installation te
   le dira : télécharge-le sur `https://www.python.org/downloads/` (bouton jaune
   *Download Python*), ouvre le fichier téléchargé et suis l'installation, puis
   reprends ici.
2. **Extrais le fichier.** Double-clique sur `BudgetBot-macOS-….zip` (Safari le fait
   parfois tout seul) et range le dossier **BudgetBot** obtenu dans ton **dossier
   personnel** (dans le Finder : menu *Aller*, puis *Départ*). Évite *Documents*,
   *Bureau* et *Téléchargements* : macOS en limite l'accès, ce qui peut gêner le
   démarrage automatique, et iCloud peut synchroniser les deux premiers, ce qui
   enverrait tes opérations en ligne.
3. **Ouvre le Terminal** :  + Espace, tape `Terminal`, puis Entrée.
4. **Tape `bash` suivi d'une espace**, sans appuyer sur Entrée.
5. **Glisse le fichier Installer BudgetBot** du dossier BudgetBot dans la fenêtre du
   Terminal, puis appuie sur Entrée. Si macOS demande si le Terminal peut accéder à
   un dossier, clique sur *OK*.
6. L'installation lève le blocage de macOS pour tout le dossier BudgetBot, télécharge
   les bibliothèques (quelques minutes), puis te pose une ou deux questions (voir
   *Les questions de l'installation*). Tape ta réponse, puis Entrée.
7. C'est fini. BudgetBot s'ouvre dans ton navigateur, et l'application
   **BudgetBot** est dans tes Applications : ouvre-la depuis le Launchpad, ou tape
   « BudgetBot » dans Spotlight ( + Espace). Tu peux la glisser dans le Dock.

> **Pourquoi le Terminal ?** Un double-clic sur **Installer BudgetBot** est le plus
> souvent refusé : macOS bloque tout ce qui arrive par Internet (WhatsApp, e-mail,
> navigateur) sans venir d'un éditeur enregistré chez Apple. Le message peut dire
> que le fichier « est endommagé » : il ne l'est pas. S'il s'affiche, clique sur
> **Annuler**, surtout pas sur *Placer dans la corbeille*. Ces explications sont
> aussi dans le fichier **SI LE MAC BLOQUE - A LIRE** du dossier BudgetBot.

## Installer sous Linux (10 minutes, une seule fois)

1. **Python.** Il faut Python 3.10 ou plus récent : il est déjà là sur Ubuntu
   22.04 et suivantes, Debian 12, Linux Mint 21, Fedora… S'il manque, installe le
   paquet `python3` de ta distribution. Pas besoin du paquet `python3-venv` : s'il
   manque, BudgetBot s'en passe.
2. **Extrais l'archive** dans ton dossier personnel : clic droit sur
   `BudgetBot-Linux-….tar.gz`, puis *Extraire ici*, ou dans un terminal :
   `tar xzf BudgetBot-Linux-*.tar.gz`
3. Ouvre un terminal dans le dossier **BudgetBot** (clic droit dans le dossier,
   *Ouvrir dans un terminal*), puis tape `./installer.sh` et Entrée. Pas de
   `sudo` : BudgetBot n'installe rien en dehors de ton compte.
4. L'installation télécharge les bibliothèques (quelques minutes), puis te pose
   une ou deux questions (voir ci-dessous).
5. C'est fini. BudgetBot s'ouvre dans ton navigateur ; **BudgetBot** et **Arrêter
   BudgetBot** sont dans le menu des applications (tape « BudgetBot »).

## Les questions de l'installation

- **« Démarrer BudgetBot automatiquement à l'ouverture de ta session ? »** Avec
  `o`, BudgetBot tourne discrètement dès que tu ouvres ta session, sans fenêtre.
  Dans le doute, réponds `n` : tu pourras toujours l'ouvrir avec son raccourci.
- **« Tu viens d'un autre ordinateur ? »** Si tu as une sauvegarde de BudgetBot
  faite sur un autre ordinateur (voir *Changer d'ordinateur*), glisse le fichier
  dans la fenêtre, puis Entrée : tout est repris. Sinon, appuie simplement sur
  Entrée.
- **« Ancienne version de BudgetBot trouvée »** : voir *Installer une nouvelle
  version*.

## Utiliser BudgetBot

**Ouvrir BudgetBot** : raccourci **BudgetBot** du Bureau (Windows), application
**BudgetBot** du Launchpad (Mac), **BudgetBot** dans le menu des applications
(Linux). Ton navigateur s'ouvre à l'adresse `http://127.0.0.1:8765`, qui désigne
ton propre ordinateur. Rien ne passe par Internet.

**Ajouter ton premier relevé :**

1. Dans l'espace client de ta banque, ouvre l'historique de tes opérations et
   cherche un bouton **Exporter** ou **Télécharger**. Choisis le format **CSV**.
   Les relevés en PDF ne fonctionnent pas : il faut l'export CSV.
2. Dans BudgetBot, onglet **Importer** : choisis le fichier, puis **Analyser ce
   fichier**. BudgetBot reconnaît tout seul le format de ta banque et te montre un
   aperçu. Rien n'est enregistré avant que tu confirmes.
3. Onglet **Validation** : BudgetBot propose une catégorie pour chaque opération,
   et c'est toi qui décides. Corrige ce qui ne va pas, puis valide. BudgetBot
   retient tes corrections : aux imports suivants, il y aura de moins en moins à
   corriger.
4. Onglet **Tableau de bord** : tes dépenses par catégorie, par mois, par année ou
   depuis le début. Clique sur une catégorie pour voir ses opérations.

**Lire les montants.** Comme sur un relevé : **+** pour l'argent entré, **−** pour
l'argent sorti. Les budgets, eux, s'affichent sans signe : ce sont des plafonds.

**Suivre l'évolution.** Sous le tableau des catégories, une courbe par mois :
choisis la catégorie à mettre en couleur, puis touche ou survole le graphique
pour lire le montant exact de chaque mois (sur téléphone, il s'affiche juste
au-dessus du graphique). Le mois en cours est en pointillés : il n'est pas fini.

**Comparer deux mois.** Onglet **Comparer** : par exemple juin et juillet côte à
côte, catégorie par catégorie, avec l'écart.

**Ne pas compter une opération, ou la supprimer.** Sur chaque ligne de la page
**Validation**, et dans le détail d'une catégorie (clique sur la catégorie depuis
le tableau de bord), il y a une case **Compter** et un bouton **Supprimer**.
Décoche **Compter**, puis **Valider la sélection** (ou **Enregistrer les
changements** dans le détail) : l'opération reste affichée (grisée), mais n'entre
plus dans aucun chiffre (dépenses, revenus, budgets, bilans, graphiques,
comparaisons). Pratique pour un achat remboursé par ton employeur ou une
opération en double. **Supprimer** la retire de partout ; elle reste récupérable
en bas du détail de sa catégorie (**Restaurer**) et ne revient pas si tu
réimportes le même relevé. Le tableau de bord signale les opérations non
comptées de la période.

**Les types de catégorie.** Le type d'une catégorie décide comment elle compte :
*Dépense* (dans les dépenses, avec un budget plafond), *Revenu*, *Épargne* (à
part, avec un objectif) et *Virement interne* (entre tes propres comptes, hors de
tous les totaux). L'épargne reste hors de l'excédent : placer de l'argent ne crée
pas de déficit, le reprendre n'est pas un revenu ; seul ce que tu retires
au-delà de ce que tu as placé compte, comme gain, dans les revenus. Si tu avais
déjà de l'épargne avant ton premier relevé, indique-la dans **Réglages**, carte
*Épargne déjà placée*. La catégorie **À classer** reçoit ce que BudgetBot n'a pas
reconnu : ses opérations **comptent quand même**, en attendant que tu les
classes (une sortie d'argent dans les dépenses, une entrée dans les revenus). Le
tableau de bord dit combien il en reste. Le détail est dans **Réglages**, sous la
liste des catégories.

**Régler tes budgets.** Onglet **Réglages** : ajoute ou renomme des catégories,
fixe un budget mensuel par catégorie, choisis à partir de quand être alerté. Un
budget modifié s'applique à partir du mois que tu choisis (ce mois-ci par
défaut) : les mois passés gardent le leur.

**Le bilan du mois.** Onglet **Bilan** : graphiques et plus grosses dépenses. Le
bouton **Télécharger anonymisé** produit une version sans les noms des commerçants,
à partager sans crainte.

**Arrêter BudgetBot** : ce n'est pas nécessaire, il ne consomme presque rien. Si
tu le souhaites : dossier **Raccourcis** de BudgetBot, puis **Arrêter BudgetBot**
(sous Linux, aussi dans le menu des applications).

## Utiliser BudgetBot sur ton téléphone (facultatif)

BudgetBot peut aussi s'ouvrir sur ton téléphone, chez toi comme ailleurs. Le
téléphone affiche BudgetBot qui tourne sur ton ordinateur : tes données restent
sur l'ordinateur, mais **il doit être allumé**, sans mise en veille, avec ta
session ouverte.

Le lien passe par **Tailscale**, une application gratuite qui crée un réseau
privé et chiffré entre tes appareils. BudgetBot n'est jamais publié sur Internet,
et seul ton compte peut l'ouvrir.

1. **Sur ton ordinateur**, installe Tailscale depuis `https://tailscale.com/download`
   (sur Mac, aussi dans l'App Store), puis connecte-toi avec un compte Google,
   Microsoft, Apple ou GitHub. Le compte Tailscale est gratuit.
2. **Sur ton téléphone**, installe l'application **Tailscale** (App Store ou Play
   Store) et connecte-toi avec **le même compte**.
3. Lance **Acces mobile** : double-clic sur **Acces mobile** dans le dossier
   BudgetBot (Windows, Mac), ou `./acces-mobile.sh` dans un terminal (Linux). Tape
   `o` puis Entrée.
4. Si une page Tailscale s'ouvre et demande d'activer HTTPS, clique sur **Enable
   HTTPS**, puis relance **Acces mobile**. Cela n'arrive qu'une fois.
5. Une page s'ouvre avec un **code à scanner**. Sur le téléphone, avec Tailscale
   connecté, scanne-le avec l'appareil photo : BudgetBot s'ouvre.
6. Pour l'avoir comme une application : sur iPhone, dans Safari, *Partager* puis
   **Sur l'écran d'accueil** ; sur Android, dans Chrome, menu ⋮ puis **Ajouter à
   l'écran d'accueil**.

> Sous Linux, Tailscale demande une autorisation la première fois. Si **Acces
> mobile** affiche « Access denied », tape une fois dans un terminal
> `sudo tailscale set --operator=$USER`, puis relance **Acces mobile**.

Depuis le téléphone, tu peux tout faire, y compris importer un relevé CSV
téléchargé sur le téléphone.

**Voir tes chiffres même quand l'ordinateur est éteint (copie hors ligne).** À la
fin, **Acces mobile** te propose de garder sur ton téléphone une copie des
dernières pages que tu as consultées : tableau de bord, catégories, bilans,
comparaisons. Quand l'ordinateur est éteint, BudgetBot les affiche, datées, avec
un bandeau « Copie hors ligne ». Tu peux les consulter, mais ni importer ni
valider : il faut pour cela que l'ordinateur soit rallumé. La copie se met à jour
toute seule chaque fois que tu ouvres une page avec l'ordinateur allumé.

> La copie est enregistrée sur le téléphone : toute personne qui le déverrouille
> peut la voir. Tu peux l'activer ou la couper à tout moment dans **Réglages**,
> puis *Sur ton téléphone*. La couper efface la copie du téléphone à sa prochaine
> connexion. Le bouton **Effacer la copie de cet appareil** l'efface tout de suite.

> Pour que ça marche à tout moment, empêche la mise en veille quand l'ordinateur
> est branché (Windows : *Paramètres* → *Système* → *Alimentation* ; Mac :
> *Réglages Système* → *Batterie* ou *Économiseur d'énergie* ; Linux : paramètres
> d'énergie), et réponds `o` au démarrage automatique lors de l'installation.

Pour retrouver le code plus tard : onglet **Réglages**, puis *Sur ton téléphone*.
Pour désactiver l'accès : relance **Acces mobile**, puis tape `d`.

## Tes données et leur sauvegarde

- Tout ce que tu importes est rangé dans le dossier **data** de BudgetBot, et tes
  réglages dans le fichier `config/personnalisation.yaml`.
- **Sauvegarde-les de temps en temps** : onglet **Réglages**, puis **Télécharger
  une sauvegarde**. Tu obtiens un seul fichier, `budgetbot-sauvegarde-AAAA-MM-JJ.zip`,
  avec tes opérations, tes règles apprises, tes catégories, budgets et réglages,
  et tes relevés.
- Ce fichier contient **toutes tes opérations** : garde-le comme un relevé
  bancaire, sur une clé USB ou un disque externe. Ne l'envoie pas par e-mail et
  ne le mets pas sur un service en ligne.
- **Ne supprime pas le dossier BudgetBot** sans sauvegarde : tes données sont
  dedans.

## Changer d'ordinateur

Tu peux passer à un nouvel ordinateur, **même d'un autre système** (de Windows à
Mac, de Mac à Linux…), sans rien refaire :

1. **Sur l'ancien ordinateur** : onglet **Réglages**, puis **Télécharger une
   sauvegarde**. Copie le fichier sur une clé USB.
2. **Sur le nouvel ordinateur** : installe BudgetBot (voir plus haut). À la
   question « Tu viens d'un autre ordinateur ? », glisse le fichier de sauvegarde
   dans la fenêtre, puis Entrée. Tout est repris : opérations, règles apprises,
   catégories, budgets, seuils d'alerte, relevés.
   Si tu as sauté la question : onglet **Réglages**, puis **Restaurer une
   sauvegarde**.
3. **Téléphone** : l'accès dépend de l'ordinateur. Relance **Acces mobile** sur le
   nouvel ordinateur, supprime l'ancienne icône du téléphone, puis scanne le
   nouveau code.

Restaurer une sauvegarde sur un BudgetBot qui contient déjà des opérations les
**remplace** : BudgetBot le demande, et garde d'abord une copie de l'état actuel
dans le dossier `data/sauvegardes`.

## Utiliser BudgetBot depuis plusieurs ordinateurs

BudgetBot garde tes données sur **un seul ordinateur**. Pour l'ouvrir aussi depuis
un autre ordinateur (un portable, l'ordinateur du bureau…), **n'installe pas une
seconde copie** : fais comme pour le téléphone. Installe Tailscale sur cet autre
ordinateur, connecte-le avec le même compte, et ouvre dans son navigateur la même
adresse que sur ton téléphone (onglet **Réglages**, *Sur ton téléphone*). Tous tes
appareils voient alors les mêmes chiffres, toujours à jour, sans rien copier.

Pourquoi pas de synchronisation automatique entre deux copies ? Deux BudgetBot qui
reçoivent chacun des relevés et des corrections finissent par se contredire. Et
mettre le dossier `data` dans Dropbox, OneDrive ou iCloud enverrait tes opérations
à un service en ligne et peut abîmer la base si BudgetBot tourne des deux côtés.
Si tu dois quand même passer d'une copie à l'autre, utilise la sauvegarde, en
sachant que la restauration remplace tout.

## Installer une nouvelle version

Si on te donne une version plus récente de BudgetBot :

1. Extrais la nouvelle version **à côté** de l'ancienne, pas par-dessus.
2. Dans le nouveau dossier, lance **Installer BudgetBot** : double-clic sous
   Windows, `bash` puis glisser le fichier dans le Terminal sur Mac (comme à la
   première installation), `./installer.sh` sous Linux. Il retrouve ton ancienne
   version et te propose de la reprendre : appuie sur Entrée.
3. Il arrête l'ancienne version, puis reprend tout : opérations importées, règles
   apprises, catégories, budgets, seuils d'alerte, bilans, et l'accès depuis ton
   téléphone (même adresse : l'icône du téléphone continue de fonctionner).
4. Vérifie que tes opérations sont bien là, puis supprime l'ancien dossier. Il
   n'a pas été modifié : tant qu'il existe, rien n'est perdu.

**Si l'installation ne propose pas de reprendre ton ancienne version** (elle
était rangée ailleurs et son raccourci a été supprimé) : dans l'ancienne
version, onglet **Réglages**, **Télécharger une sauvegarde** ; puis restaure-la
dans la nouvelle (onglet **Réglages**, **Restaurer une sauvegarde**) et relance
**Acces mobile** si tu utilises ton téléphone. Si ton ancienne version n'a pas
encore ce bouton (versions d'octobre 2026 et avant) : arrête-la, copie son
dossier `data` dans le nouveau dossier ainsi que son fichier
`config/personnalisation.yaml` s'il existe, en acceptant de remplacer les
fichiers, puis relance **Installer BudgetBot**.

## Désinstaller

1. Arrête BudgetBot : dossier **Raccourcis**, puis **Arrêter BudgetBot**.
2. Retire le démarrage automatique, si tu l'avais choisi. **Windows** : touches
   **Windows + R**, tape `shell:startup` puis Entrée, et supprime **BudgetBot** dans
   le dossier qui s'ouvre. **Mac** : dans le Finder, menu *Aller* → *Aller au
   dossier…*, tape `~/Library/LaunchAgents`, et supprime
   `local.budgetbot.service.plist`. **Linux** : supprime
   `~/.config/autostart/budgetbot.desktop`.
3. Supprime les raccourcis : le raccourci du Bureau (Windows), l'application
   BudgetBot de tes Applications (Mac), ou `~/.local/share/applications/budgetbot*.desktop`
   (Linux).
4. Supprime le dossier BudgetBot, après avoir fait une sauvegarde si tu veux
   garder tes données.

## Si ça ne marche pas

| Ce que tu vois | Ce qu'il faut faire |
|---|---|
| « Windows a protégé votre ordinateur » | Clique sur *Informations complémentaires*, puis *Exécuter quand même*. |
| « Il manque le dossier python » (Windows) | Tu as ouvert le fichier depuis l'intérieur du zip. Refais l'étape 2 (Extraire tout). |
| Mac : « est endommagé et ne peut pas être ouvert », « Apple ne peut pas vérifier… », « développeur non identifié » | Le fichier n'est pas abîmé. Clique sur **Annuler**, jamais sur *Placer dans la corbeille*, puis lance l'installation depuis le Terminal (*Installer sur Mac*, étapes 3 à 5). |
| « Ce dossier est synchronisé avec OneDrive » (ou iCloud, Dropbox, Google Drive) | Tes opérations partiraient en ligne. Réponds `n`, déplace le dossier BudgetBot dans ton dossier personnel, puis relance l'installation. |
| Mac, Linux : « Python 3.10 (ou plus récent) est introuvable » | Mac : installe Python depuis `https://www.python.org/downloads/`. Linux : installe le paquet `python3`. Puis relance l'installation. |
| Mac, Linux : « Le téléchargement a échoué » | Vérifie ta connexion Internet, puis relance l'installation : ce qui est déjà téléchargé est gardé. |
| Linux : « Impossible de créer l'environnement Python » | Installe `python3-venv` (Debian, Ubuntu : `sudo apt install python3-venv`), puis relance `./installer.sh`. |
| Le navigateur ne s'ouvre pas | Ouvre-le toi-même et tape l'adresse `http://127.0.0.1:8765` |
| « Le port 8765 est utilisé par un autre programme » | Ouvre `config/config.yaml` avec un éditeur de texte (Bloc-notes, TextEdit…). Dans la section `web`, remplace `8765` par `8775`, enregistre, puis relance BudgetBot. L'adresse devient `http://127.0.0.1:8775`. |
| Rien ne se passe au clic sur le raccourci | Lance **Lancer BudgetBot** dans le dossier BudgetBot (`./lancer.sh` sous Linux) : une fenêtre affiche ce qui se passe. Laisse-la ouverte pendant que tu utilises BudgetBot. |
| L'antivirus bloque BudgetBot | Le dossier contient Python (signé par la Python Software Foundation), des bibliothèques Python très répandues (pandas, matplotlib…) et des fichiers texte. Autorise le dossier BudgetBot dans ton antivirus. |
| BudgetBot injoignable sur le téléphone | Vérifie que l'ordinateur est allumé (pas en veille) et BudgetBot ouvert, puis que Tailscale est connecté sur le téléphone, avec le même compte que sur l'ordinateur. Si la copie hors ligne est activée, la page « injoignable » liste les pages consultables malgré tout. |
| Linux : **Acces mobile** affiche « Access denied » | Tape une fois `sudo tailscale set --operator=$USER`, puis relance **Acces mobile**. |
| Un relevé est refusé à l'import | Le message explique ce qui coince. Transmets-le, avec le nom de ta banque, à la personne qui t'a donné BudgetBot. |

## Confidentialité

- **Rien n'est envoyé sur Internet.** BudgetBot n'écoute que sur ton propre
  ordinateur : sans l'accès mobile, il est invisible depuis le réseau. Avec
  l'accès mobile, seuls tes appareils connectés à ton compte Tailscale peuvent le
  joindre, par une connexion chiffrée de bout en bout ; Tailscale met tes
  appareils en relation mais ne voit pas tes chiffres.
- Sur Mac et sous Linux, la seule connexion à Internet est le téléchargement des
  bibliothèques pendant l'installation, avant tout import : aucune donnée ne part.
- **Aucune intelligence artificielle.** Le classement des opérations repose sur
  des règles et, après quelques dizaines d'opérations validées, sur un petit
  calcul statistique fait sur ton ordinateur, à partir de tes seules opérations.
- **Personne d'autre n'a accès à tes chiffres**, pas même la personne qui t'a
  donné BudgetBot : ils ne sont que sur ton ordinateur.

---

*BudgetBot — version du {VERSION}.*
