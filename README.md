# BudgetBot

Catégorisation automatique des dépenses à partir d'un relevé bancaire CSV,
suivi de budget mensuel et alertes de dépassement. Tout tourne en local :
aucun appel réseau, aucune API, aucune donnée qui quitte la machine.

![Tableau de bord, données de démonstration](docs/apercu.png)

## Fonctionnalités

- **Import sans configuration** : détection automatique de l'encodage, du
  séparateur, de la ligne d'en-tête, du rôle des colonnes, du format de date
  et du séparateur décimal. Dédoublonnage par empreinte de transaction.
- **Catégorisation en cascade** : règles apprises, règles de configuration,
  puis classifieur scikit-learn optionnel. Chaque proposition affiche sa source
  et sa confiance.
- **Apprentissage** : une correction devient une règle sur la « signature » du
  commerçant (libellé débarrassé des dates, numéros de carte et références),
  appliquée à tous les relevés suivants.
- **Bilan** : budgets par catégorie, projection de fin de mois, comparaison de
  périodes, évolution mensuelle, rapport HTML autonome.
- **Profils** : plusieurs personnes sur la même machine, chacune avec sa base.

![Validation des catégories proposées](docs/validation.png)

## Confidentialité

- Le serveur Flask n'écoute que sur `127.0.0.1` et refuse de démarrer s'il est
  configuré pour être exposé ailleurs.
- L'accès depuis le téléphone passe par Tailscale, limité aux comptes autorisés.
- Les données financières (`data/`, `profils/`, fichiers CSV) sont exclues du dépôt.

## Architecture

```
relevé CSV ─► ingestion.py ─► SQLite (à valider)
                  │
                  ▼
           categorisation.py   règle apprise > règle de config > classifieur
                  │
                  ▼
           web.py               validation humaine, propagation par commerçant
                  │
                  ▼
           apprentissage.py     corrections ─► règles durables, réentraînement
                  │
                  ▼
           budget.py / rapport.py   agrégats, seuils, projection, rapport HTML
```

## Stack

Python, Flask, SQLite, pandas, scikit-learn, matplotlib.

## Essayer avec des données fictives

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\python -m budgetbot demo
.\.venv\Scripts\python -m budgetbot importer data\incoming\exemple_releve.csv
```

`demo` génère un relevé entièrement synthétique, volontairement difficile à
lire (latin-1, lignes parasites, colonnes Débit/Crédit séparées) pour éprouver
la détection automatique.

## Documentation

[docs/GUIDE.md](docs/GUIDE.md) : utilisation complète, configuration, formats de
banque gérés, accès mobile, sauvegarde, paquet autonome.
