# Boutique Telegram Bot

Bot Telegram de boutique (catalogue, panier, commande, paiement, admin) en Python / aiogram 3.

## Fonctionnalités

- Catalogue par catégories, fiches produit avec photo et stock.
- Panier : ajout, quantité +/-, suppression, vidage.
- Commande : récapitulatif + choix du paiement.
- Paiement par carte via Telegram Payments (si `PAYMENT_PROVIDER_TOKEN` fourni).
- Paiement manuel : la commande est notifiée aux admins pour suivi.
- Panneau admin : catégories, produits (ajout, masquer, supprimer), commandes.
- Stockage PostgreSQL (asyncpg), prix en centimes (pas de flottant).

## Installation

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # puis renseigner BOT_TOKEN et ADMIN_IDS
python bot.py
```

## Configuration (`.env`)

| Variable | Rôle |
|---|---|
| `BOT_TOKEN` | Jeton du bot (@BotFather). |
| `ADMIN_IDS` | IDs Telegram admins, séparés par des virgules. |
| `PAYMENT_PROVIDER_TOKEN` | Jeton paiement (@BotFather > Payments). Vide = paiement manuel seul. |
| `CURRENCY` | Devise ISO 4217 (EUR, USD, …). |
| `DATABASE_URL` | Chaîne PostgreSQL (Railway: `${{Postgres.DATABASE_URL}}`). |

## Utilisation

- Côté client : `/start` → Boutique → produit → panier → Commander.
- Côté admin : `/admin` → ajouter catégorie puis produits.

## Structure

```
bot.py            # point d'entrée, polling
config.py         # config via .env
database.py       # couche SQLite
keyboards.py      # claviers inline
utils.py          # prix / helpers
handlers/
  user.py         # menu, catalogue
  cart.py         # panier, checkout, paiement
  admin.py        # panneau admin (FSM)
```

## Notes

- Déploiement Railway: service bot (worker via Procfile) + base Postgres.
- Testé: flux DB sur PostgreSQL réel + compilation. Nécessite `BOT_TOKEN` et `DATABASE_URL` pour tourner.
- Pour les paiements carte, activez un fournisseur via @BotFather et testez d'abord avec un provider de test (ex. Stripe test).
