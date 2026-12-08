# BudgetBot — notice d'utilisation

Cette notice est destinée à la personne qui va **utiliser** BudgetBot, sur son
propre profil. Elle peut être imprimée ou envoyée telle quelle.

---

## À remplir par la personne qui héberge BudgetBot

Avant de transmettre cette notice, complète ce tableau. Les valeurs exactes sont
affichées par la commande `python -m budgetbot profil --detail`.

| Information | Valeur |
|---|---|
| Ton prénom (nom du profil) | ……………………………… |
| Adresse de BudgetBot | `https://……………………….ts.net:…………/` |
| Identité Tailscale attendue | ……………………………… |
| Nom du tailnet à rejoindre | ……………………………… |
| À qui demander de l'aide | ……………………………… |

---

## 1. Ce qu'est BudgetBot, et où vivent tes données

BudgetBot lit les relevés de ta banque, range chaque opération dans une
catégorie (alimentation, transport, loisirs…) et te prévient quand tu t'approches
du budget que tu t'es fixé.

Trois choses qu'il faut savoir d'emblée :

- **Tes données ne quittent jamais l'ordinateur qui héberge BudgetBot.** Il n'y a
  aucun compte en ligne, aucun service tiers, aucun envoi vers Internet. Le
  programme n'a même pas la capacité technique d'appeler un serveur distant.
- **Aucune intelligence artificielle n'intervient.** Le classement des opérations
  repose sur des règles écrites (« si le libellé contient CARREFOUR, alors
  alimentation ») et, à partir de quelques dizaines d'opérations que tu as
  validées, sur un petit modèle statistique entraîné **sur ton ordinateur
  uniquement, à partir de tes seules opérations**. Rien n'est envoyé à ChatGPT,
  Claude, Ollama ou quoi que ce soit d'autre. Il n'y a aucun modèle de langage
  dans ce projet.
- **Ton profil est séparé de celui des autres utilisateurs.** Tes opérations, tes
  catégories, tes budgets et tes relevés vivent dans un dossier qui t'est
  propre. Les autres profils tournent dans un autre dossier, sur une autre adresse,
  avec une autre base de données. Aucune page de ton BudgetBot ne peut afficher
  les chiffres de quelqu'un d'autre, et réciproquement.

En contrepartie : **l'ordinateur qui héberge BudgetBot doit être allumé et sa
session ouverte** pour que tu puisses consulter tes chiffres. BudgetBot n'est pas
un service dans le cloud : ton téléphone consulte cet ordinateur, il ne stocke
rien lui-même.

## 2. Ce dont tu as besoin

- Un iPhone, un Android ou un ordinateur.
- L'application **Tailscale** (gratuite), qui crée un réseau privé entre tes
  appareils et l'ordinateur qui héberge BudgetBot. C'est le seul chemin d'accès :
  BudgetBot n'est pas publié sur Internet.
- Une invitation à rejoindre le tailnet, envoyée par la personne qui héberge
  BudgetBot.

## 3. Rejoindre le réseau privé (une seule fois)

1. Tu reçois par courriel une invitation Tailscale. Ouvre-la et accepte-la.
2. Installe l'application **Tailscale** depuis l'App Store ou le Play Store.
3. Connecte-toi avec **le même compte que celui qui a reçu l'invitation**
   (Google, Microsoft, GitHub… selon l'invitation). C'est important : BudgetBot
   reconnaît cette identité précise, et refuse toutes les autres.
4. Dans l'application Tailscale, laisse l'interrupteur sur **actif**.

Si l'interrupteur est éteint, BudgetBot sera injoignable. C'est normal.

## 4. Installer BudgetBot sur l'écran d'accueil

BudgetBot n'est pas sur l'App Store : c'est une page web qui s'installe comme une
application.

**Sur iPhone** — ouvre l'adresse du tableau ci-dessus **dans Safari** (pas Chrome,
l'installation n'y fonctionne pas), puis *Partager* → **Sur l'écran d'accueil**.
Une icône BudgetBot apparaît, et l'application s'ouvre sans barre d'adresse.

**Sur Android** — ouvre l'adresse dans Chrome, puis menu ⋮ → **Ajouter à l'écran
d'accueil**.

**Sur ordinateur** — ouvre simplement l'adresse dans ton navigateur et mets-la en
favori.

**Copie hors ligne (facultative).** Dans **Réglages**, puis *Sur ton téléphone*, tu
peux demander à ton téléphone de garder une copie des dernières pages consultées.
Quand l'ordinateur hôte est éteint, il les affiche, datées et en lecture seule.
Toute personne qui déverrouille ton téléphone peut alors les voir.

## 5. Récupérer le relevé de ta banque

BudgetBot lit des fichiers **CSV**. Presque toutes les banques savent en produire.
Le chemin varie, mais c'est toujours la même idée :

- cherche dans ton espace client une rubrique *Historique*, *Opérations* ou
  *Relevés* ;
- choisis une période (le mois écoulé, par exemple) ;
- cherche un bouton **Exporter**, **Télécharger** ou une icône de téléchargement,
  et choisis le format **CSV** (parfois appelé « Excel/CSV » ou « tableur »).

Deux précisions utiles :

- **Les PDF ne fonctionnent pas.** Un relevé PDF est une image de page, pas un
  tableau de chiffres. Il faut l'export CSV.
- **Tu n'as pas à préparer le fichier.** BudgetBot détecte tout seul l'encodage,
  le séparateur, le nom des colonnes et le format des dates. Les exports de
  Revolut, Boursobank, et des banques classiques passent sans réglage. Donne-lui
  le fichier tel que la banque te l'a livré.

Si ton export est refusé avec un message d'erreur, transmets ce message à la
personne qui héberge BudgetBot : le format est peut-être à ajouter.

## 6. Importer le relevé

1. Ouvre BudgetBot, onglet **Importer**.
2. Choisis ton fichier CSV, puis **Analyser ce fichier**.
3. BudgetBot affiche ce qu'il a compris : le format détecté, le nombre
   d'opérations, et la catégorie qu'il propose pour chacune. **Rien n'est encore
   enregistré à ce stade.** C'est un aperçu.
4. Si l'aperçu te paraît juste, confirme. Sinon, reviens en arrière : aucune
   trace n'est gardée.

Tu peux réimporter le même fichier sans crainte : les opérations déjà connues
sont reconnues et ne sont pas comptées deux fois. Tu peux aussi importer des
périodes qui se chevauchent.

## 7. Vérifier et valider (l'étape à ne pas sauter)

Onglet **Validation**. C'est ici que tu as le dernier mot : BudgetBot *propose*,
tu *décides*.

- Chaque ligne affiche le libellé, le montant et la catégorie proposée.
- Les propositions dont BudgetBot n'est pas sûr sont signalées comme à revoir :
  commence par celles-là.
- Pour corriger, change simplement la catégorie dans la liste déroulante.
- Une opération en double, ou qui ne doit pas entrer dans tes chiffres :
  décoche **Compter**, ou clique **Supprimer** (voir plus bas).
- Coche les lignes qui te conviennent, puis valide.

Les opérations encore en attente sont **déjà comptées** dans le tableau de bord,
avec la catégorie proposée. Un bandeau en haut de page indique combien il en
reste et précise que les totaux ne sont pas définitifs. Quand tout est validé, le
bandeau passe au vert : « Les chiffres sont définitifs. »

**BudgetBot retient tes corrections.** Si tu reclasses « STRIPE KALEIDO » en
loisirs, la case *Propager aux libellés identiques* (cochée par défaut) applique
la même catégorie aux autres opérations de ce commerçant, et les prochains
imports le classeront là d'emblée, sans rien avoir à refaire. Les règles ainsi apprises
sont visibles — et annulables — dans l'onglet **Règles apprises**. Les premiers
imports demandent donc un peu d'attention ; les suivants presque plus.

## 8. Lire le tableau de bord

Les montants suivent la convention d'un relevé bancaire :

> **+ = argent entré sur ton compte · − = argent sorti**

Ainsi, « Alimentation −645,70 € » signifie que 645,70 € sont sortis en courses.
L'**excédent** est la somme des deux tuiles signées : revenus + dépenses. Tu
peux l'additionner de tête, sans soustraction à faire.

L'**épargne** est à part, hors de l'excédent : l'argent que tu places reste à
toi. Mettre 3 500 € sur ton livret ne crée donc pas un déficit de 3 500 €, et les
reprendre n'est pas un revenu. Seul ce que tu retires **au-delà** de ce que tu as
placé est un gain : il compte dans tes revenus (la tuile l'indique : « dont … gagnés
sur ton épargne »). Exemples :

- tu places 3 500 €, puis tu retires 4 000 € : 500 € de gain, comptés en revenus ;
- tu places 3 500 €, puis tu retires 2 000 € : aucun gain, il reste 1 500 €
  placés ; si tu retires ensuite 1 600 €, les 100 € de trop sont un gain.

Si tu avais déjà de l'épargne avant ton premier relevé importé, indique-la dans
**Réglages**, carte *Épargne déjà placée* : sinon, la retirer passerait pour un
gain.

Les **budgets**, en revanche, sont affichés **sans signe** (« 645 sur 700 € ») :
ce sont des plafonds que tu t'es fixés, pas des mouvements d'argent.

En haut de page, tu choisis la période : un **mois**, une **année**, ou **depuis
le début**. Clique sur une catégorie pour voir, ligne à ligne, les opérations qui
la composent — et les reclasser si besoin.

### Suivre l'évolution mois par mois

Sous le tableau des catégories, le graphique **Évolution par mois** trace une
courbe par catégorie. Touche une pastille pour mettre une catégorie en couleur
(les autres restent en gris). Touche ensuite le graphique et glisse le doigt : le
mois, le montant de la catégorie et le total s'affichent juste au-dessus. Sur un
ordinateur, survole-le à la souris ou utilise les flèches du clavier.

Le mois en cours est relié en pointillés et marqué « (au 5) » : il n'est pas
fini, sa valeur n'est que partielle. *Valeurs exactes, mois par mois* déplie les
mêmes chiffres en tableau.

### Comparer deux mois

Onglet **Comparer**, ou lien *Comparer avec…* sous le choix de période : deux
mois (ou deux années) côte à côte, par exemple juin et juillet. Tu y vois les
totaux, puis chaque catégorie. **Écart = B − A** : positif quand la seconde
période te laisse plus d'argent (moins dépensé ou plus reçu). *Inverser* échange
les deux périodes.

### Ne pas compter une opération, ou la supprimer

Sur la page **Validation** et dans le détail d'une catégorie, chaque opération a
une case **Compter**. Décoche-la (puis **Valider la sélection**, ou **Enregistrer
les changements** dans le détail) : l'opération reste affichée, grisée, mais
n'entre plus dans aucun chiffre. Utile pour un achat qu'on te rembourse, ou une
opération en double. **Supprimer** la retire de partout ; elle reste récupérable
en bas du détail de sa catégorie et ne revient pas si tu réimportes le même
relevé.

### Les opérations « À classer »

Ce que BudgetBot ne reconnaît pas va dans **À classer**. Ces opérations
**comptent déjà** : une sortie d'argent dans les dépenses, une entrée dans les
revenus. Ainsi, rien ne disparaît des totaux en attendant que tu les classes. Le
tableau de bord indique combien il en reste, avec un lien pour les classer.

## 9. Régler tes catégories, tes budgets et tes alertes

Onglet **Réglages**. Tout y est modifiable, sans toucher à un fichier :

- **ajouter ou renommer une catégorie**, changer sa couleur ;
- **fixer un budget mensuel** par catégorie — ou le laisser vide, auquel cas la
  catégorie est simplement suivie, sans alerte. Un budget modifié vaut **à
  partir du mois choisi** dans *Budgets modifiés : à partir de…* (ce mois-ci par
  défaut) : les mois passés gardent leur budget, et tes bilans passés ne
  changent pas. *Pour tous les mois* réécrit aussi le passé. Les changements
  prévus s'affichent sous le budget (« 200 € au départ → 100 € dès janvier
  2027 ») ; la croix  en annule un ;
- **régler les seuils d'alerte** : par défaut, avertissement à 80 % du budget,
  alerte à 100 %.

L'épargne se comporte à l'inverse des autres catégories : c'est un **objectif** à
atteindre, pas un plafond à ne pas dépasser. Y mettre 100 % de ta cible est une
réussite, et BudgetBot ne t'alertera pas pour ça. La carte **Épargne déjà
placée** reçoit ce que tu avais placé avant ton premier relevé, et montre le
capital estimé de chaque épargne.

Tes réglages sont les tiens : ils ne modifient pas ceux des autres profils.

**Sauvegarde.** Toujours dans **Réglages**, **Télécharger une sauvegarde** te
donne un fichier avec toutes tes opérations, tes règles et tes réglages. Il te
permet de repartir de là sur ton propre BudgetBot, sur n'importe quel ordinateur
(Windows, Mac ou Linux) : **Restaurer une sauvegarde**. Ce fichier contient toutes
tes opérations : garde-le pour toi, sur une clé USB, jamais sur un service en
ligne.

## 10. Le bilan (mois, année, depuis le début)

Onglet **Bilan** : la page récapitulative de la période choisie, un mois, une
année ou depuis le début. En tête, le graphique d'évolution ; puis les alertes
budgétaires, trois graphiques (budget contre réalisé, répartition des dépenses,
tendance) et les plus grosses opérations de la période.

Le bouton de téléchargement produit un fichier HTML **autonome** : les graphiques
sont inclus dedans, il s'ouvre sans connexion et sans BudgetBot. Pratique pour
l'archiver ou l'imprimer.

Pour le transmettre à quelqu'un, utilise plutôt **Télécharger anonymisé** :
chaque libellé y devient « Libellé masqué A », « Libellé masqué B »… (une lettre
par commerçant, rien n'est tiré du nom d'origine). Les montants, les dates et les
catégories restent. Utile si un libellé contient le nom d'un proche, comme un
virement à un ami.

## 11. Qui voit quoi

- **Toi** : ton profil, depuis tes appareils connectés au tailnet, avec ton
  identité Tailscale. Toute autre identité est refusée, y compris celle des
  autres utilisateurs de BudgetBot.
- **La personne qui héberge BudgetBot** : elle administre l'ordinateur sur lequel
  ton profil est stocké. Techniquement, elle a donc accès aux fichiers de cet
  ordinateur, comme pour n'importe quel dossier qui y vivrait. Elle ne voit pas
  tes chiffres dans *son* BudgetBot — les profils sont étanches — mais le
  cloisonnement est logiciel, pas un coffre-fort. C'est une relation de
  confiance, à considérer avant de commencer.
- **Personne d'autre.** Ni Tailscale, ni ta banque, ni aucun éditeur de logiciel.
  Rien ne sort de la machine.

Les journaux techniques de BudgetBot enregistrent les adresses des pages
consultées et les erreurs. BudgetBot n'y écrit jamais un libellé ni un montant.

## 12. Si ça ne marche pas

| Ce que tu vois | Ce qu'il faut faire |
|---|---|
| « Injoignable », page blanche, délai d'attente | Vérifie que Tailscale est **actif** sur ton appareil, puis que l'ordinateur hôte est allumé et sa session ouverte. |
| « Accès refusé » | Tu es connecté à Tailscale avec un autre compte que celui invité. Déconnecte-toi de Tailscale et reconnecte-toi avec le bon. |
| « Accès refusé » alors que le compte est le bon | Signale-le : ton identité doit être ajoutée à la liste des personnes autorisées sur ton profil. |
| Import refusé avec un message d'erreur | Transmets le message tel quel, avec le nom de ta banque. Le format est peut-être à ajouter. |
| Les chiffres semblent faux | Regarde d'abord le bandeau du tableau de bord : des opérations en attente y sont comptées avec une catégorie seulement proposée. Valide-les, puis clique sur la catégorie concernée pour voir les opérations ligne à ligne. |
| Un bandeau rouge parle d'une « date impossible » | Une opération porte une date absurde (par exemple 31/12/9999), venue d'un ancien import. Elle n'est comptée dans aucune période. Clique sur *Les supprimer*, puis réimporte le relevé corrigé si elle comptait. |
| Une opération est dans la mauvaise catégorie | Clique sur la catégorie, change-la sur la ligne. La correction se propage aux opérations du même commerçant. |
| L'icône a disparu de l'écran d'accueil | Réinstalle-la (étape 4). Rien n'est perdu : les données sont sur l'ordinateur hôte, pas sur ton téléphone. |

---

*BudgetBot est un outil personnel, pas un service commercial. Il n'y a ni compte,
ni abonnement, ni conditions d'utilisation : juste un programme qui tourne sur
l'ordinateur d'une personne que tu connais.*
