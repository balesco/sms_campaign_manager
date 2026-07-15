# SMS Campaign Manager

Application desktop Python pour l'envoi de campagnes SMS via des téléphones GSM connectés par USB (commandes AT / ports COM), sans passerelle en ligne.

## Prérequis

- Python 3.12+
- Un ou plusieurs téléphones GSM connectés via USB (reconnus comme ports COM/ttyUSB)

## Installation

```bash
# 1. Cloner ou décompresser le projet
cd sms_campaign_manager

# 2. Créer un environnement virtuel (recommandé)
python -m venv .venv
source .venv/bin/activate        # Linux / macOS
.venv\Scripts\activate           # Windows

# 3. Installer les dépendances
pip install -r requirements.txt

# 4. Lancer l'application
python main.py
```

## Utilisation

### 1. Appareils
- Branchez un ou plusieurs téléphones GSM via USB
- Allez dans **Appareils** → cliquez **Scanner les ports**
- Cliquez **Connecter** sur chaque port détecté

### 2. Contacts
- Allez dans **Contacts** → **Importer CSV** ou **Importer XLSX**
- Le fichier doit avoir une ligne d'en-tête
- Mappez la colonne contenant les numéros de téléphone
- Les autres colonnes deviennent automatiquement des variables

Exemple de fichier CSV :
```
Nom,Téléphone,Formation,Date,Ville
Ahmed,+23566000001,Python,15/07,N'Djamena
Fatima,+23566000002,Excel,16/07,Moundou
```

### 3. Campagne
- Allez dans **Campagnes**
- Entrez un nom de campagne
- Rédigez le message avec des variables `%nom_colonne%` :

```
Bonjour %nom%,

Votre inscription à la formation %formation% est confirmée.
Rendez-vous le %date% à %ville%.

Cordialement
```

- L'aperçu se met à jour en temps réel
- Configurez le délai et le nombre de tentatives
- Cliquez **Lancer la campagne**

### 4. Journaux
- Visualisez les échanges AT en temps réel
- Filtrez par port
- Activez/désactivez le défilement automatique

## Architecture

```
sms_campaign_manager/
├── main.py                  # Point d'entrée
├── requirements.txt
├── database/
│   └── db_manager.py        # SQLite (devices, contacts, campaigns, logs)
├── core/
│   ├── serial_manager.py    # Commandes AT via pySerial
│   ├── device_manager.py    # Gestion des appareils GSM en threads
│   ├── campaign_engine.py   # Moteur d'envoi multi-appareils + retry
│   └── template_engine.py   # Substitution de variables %var%
├── ui/
│   ├── main_window.py       # Fenêtre principale + navigation
│   └── pages/
│       ├── dashboard.py     # Vue d'ensemble
│       ├── devices.py       # Gestion des appareils
│       ├── contacts.py      # Import et gestion des contacts
│       ├── campaigns.py     # Création et suivi des campagnes
│       ├── logs.py          # Journaux AT en temps réel
│       └── settings.py      # Paramètres
└── utils/
    └── validators.py        # Validation des numéros de téléphone
```

## Base de données

Stockée dans `~/.sms_campaign_manager/data.db` (SQLite).

Tables : `devices`, `contacts`, `campaigns`, `campaign_recipients`, `logs`

## Fonctionnalités

- ✅ Détection automatique des ports COM
- ✅ Connexion et monitoring des appareils GSM
- ✅ Import CSV / XLSX avec mappage de colonnes
- ✅ Éditeur de template avec variables `%var%`
- ✅ Aperçu en temps réel du message personnalisé
- ✅ Envoi multi-appareils en parallèle
- ✅ Retry configurable sur erreur AT
- ✅ Dashboard de progression en temps réel
- ✅ Journal des commandes AT
- ✅ Persistance SQLite complète

## Améliorations futures

- SMS Unicode / multipart
- Rapports de livraison
- Campagnes planifiées
- Lecteur de boîte de réception
- API REST
- Interface web
