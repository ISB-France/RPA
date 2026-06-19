"""
Configuration du projet RPA — Version 2 (avec SharePoint)
Personnalise les paramètres ci-dessous selon ton besoin.
"""

import os
from dotenv import load_dotenv

load_dotenv()

# =============================================
# IDENTIFIANTS SITE WEB (chargés depuis .env)
# =============================================
SITE_URL = os.getenv("SITE_URL")
SITE_USERNAME = os.getenv("SITE_USERNAME")
SITE_PASSWORD = os.getenv("SITE_PASSWORD")

# =============================================
# SHAREPOINT (chargés depuis .env)
# =============================================
# Ces infos viennent de l'App Registration créée par ton IT dans Azure AD
SHAREPOINT_TENANT_ID = os.getenv("SHAREPOINT_TENANT_ID")        # ID du tenant Azure
SHAREPOINT_CLIENT_ID = os.getenv("SHAREPOINT_CLIENT_ID")        # ID de l'application
SHAREPOINT_CLIENT_SECRET = os.getenv("SHAREPOINT_CLIENT_SECRET")  # Secret de l'application
SHAREPOINT_SITE_URL = os.getenv("SHAREPOINT_SITE_URL")          # Ex: "https://taboite.sharepoint.com/sites/MonSite"
SHAREPOINT_UPLOAD_FOLDER = os.getenv("SHAREPOINT_UPLOAD_FOLDER", "RPA-Temporaire")  # Dossier de destination

# =============================================
# CHEMINS LOCAUX
# =============================================
DOWNLOAD_DIR = "downloads/"    # Fichiers téléchargés temporairement en local

# =============================================
# CONFIGURATION EXCEL
# =============================================
EXCEL_CONFIG = {
    "code_column": "A",        # Colonne contenant le code à chercher
    "verdict_column": "CG",     # Colonne où écrire le verdict
    "confiance_column": "CH",     # Colonne où écrire le verdict
    "comment_column": "CI",     # Colonne où écrire le commentaire
    "start_row": 2,            # Première ligne de données (après l'en-tête)
}

# =============================================
# FILTRAGE DES FICHIERS PAR NOM
# =============================================
FILE_FILTER = {
    "allowed_extensions": [".pdf", ".xlsx", ".xls"],

    "include_keywords": [
        "cctp",
        "bardage",
        "Claire-voie",
        "Claire voie",
        "dpgf",
        "charpente",
        "structure",
        "bois",
        "go",
        "plans",
        "plan",
        "coupe",
        "coupes",
        "structure",
        "str",
        "gros oeuvre",
        "Façade",
        "Façades",
        "gros œuvre",
        "ossature",
        "plancher",
        "ph",
        "r+1",
        "r+2",
        "r+3",
        "r+4",
        "r+5",
        "quantité",
        "prix",
        "descriptif",
    ],

    "exclude_keywords": [
        "photo",
        "logo",
        "plan de masse",
        "assurance",
        "administratif",
        "reglement",
        "acte",
        "rict",
        "couverture"
        "electricite",
        "plomberie",
        "cvc",
        "chauffage",
        "peinture",
        "carrelage",
        "serrurerie",
        "menuiserie int",
    ],
}
