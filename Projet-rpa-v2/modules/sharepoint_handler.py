"""
Module d'upload vers SharePoint via Microsoft Graph API.
Gère l'authentification Azure AD et l'envoi des fichiers.

PRÉREQUIS :
Ton IT doit créer une "App Registration" dans Azure AD (Microsoft Entra) avec :
   1. Permissions API Microsoft Graph :
      - Sites.ReadWrite.All (Application)
      - Files.ReadWrite.All (Application)
   2. Un Client Secret
   3. Consentement admin accordé

Ton IT saura faire ça — c'est une opération standard.
"""

import os
import requests
from config import (
    SHAREPOINT_TENANT_ID,
    SHAREPOINT_CLIENT_ID,
    SHAREPOINT_CLIENT_SECRET,
    SHAREPOINT_SITE_URL,
    SHAREPOINT_UPLOAD_FOLDER,
)


class SharePointUploader:
    """Gère l'authentification et l'upload vers SharePoint."""

    def __init__(self):
        self.access_token = None
        self.site_id = None
        self.drive_id = None

    def authenticate(self):
        """
        Obtient un token d'accès via Azure AD (OAuth2 client_credentials).
        C'est l'étape d'authentification — appelée une seule fois au début.
        """
        print("🔑 Authentification SharePoint...")

        token_url = f"https://login.microsoftonline.com/{SHAREPOINT_TENANT_ID}/oauth2/v2.0/token"

        response = requests.post(token_url, data={
            "grant_type": "client_credentials",
            "client_id": SHAREPOINT_CLIENT_ID,
            "client_secret": SHAREPOINT_CLIENT_SECRET,
            "scope": "https://graph.microsoft.com/.default",
        })

        if response.status_code != 200:
            raise Exception(f"Erreur d'authentification SharePoint : {response.text}")

        self.access_token = response.json()["access_token"]
        print("✅ Authentification SharePoint réussie.")

        # Récupérer l'ID du site SharePoint
        self._get_site_and_drive_ids()

    def _get_site_and_drive_ids(self):
        """Récupère les identifiants internes du site et du drive SharePoint."""
        headers = {"Authorization": f"Bearer {self.access_token}"}

        # Extraire le hostname et le chemin du site depuis l'URL
        # Ex: "https://taboite.sharepoint.com/sites/MonSite"
        #  → hostname = "taboite.sharepoint.com"
        #  → site_path = "/sites/MonSite"
        from urllib.parse import urlparse
        parsed = urlparse(SHAREPOINT_SITE_URL)
        hostname = parsed.hostname
        site_path = parsed.path

        # Obtenir le Site ID
        site_url = f"https://graph.microsoft.com/v1.0/sites/{hostname}:{site_path}"
        response = requests.get(site_url, headers=headers)

        if response.status_code != 200:
            raise Exception(f"Site SharePoint introuvable : {response.text}")

        self.site_id = response.json()["id"]

        # Obtenir le Drive ID (bibliothèque de documents par défaut)
        drives_url = f"https://graph.microsoft.com/v1.0/sites/{self.site_id}/drives"
        response = requests.get(drives_url, headers=headers)

        if response.status_code != 200:
            raise Exception(f"Impossible de lister les drives : {response.text}")

        drives = response.json()["value"]
        # Prendre le premier drive (généralement "Documents")
        self.drive_id = drives[0]["id"]

    def create_folder(self, folder_name: str):
        """
        Crée un sous-dossier dans le dossier de destination SharePoint.
        Ex: RPA-Temporaire/CODE-001/
        """
        headers = {
            "Authorization": f"Bearer {self.access_token}",
            "Content-Type": "application/json",
        }

        url = (
            f"https://graph.microsoft.com/v1.0/drives/{self.drive_id}"
            f"/root:/{SHAREPOINT_UPLOAD_FOLDER}/{folder_name}"
        )

        # Vérifier si le dossier existe déjà
        response = requests.get(url, headers=headers)
        if response.status_code == 200:
            return  # Le dossier existe déjà

        # Créer le dossier
        parent_url = (
            f"https://graph.microsoft.com/v1.0/drives/{self.drive_id}"
            f"/root:/{SHAREPOINT_UPLOAD_FOLDER}:/children"
        )

        response = requests.post(parent_url, headers=headers, json={
            "name": folder_name,
            "folder": {},
            "@microsoft.graph.conflictBehavior": "replace",
        })

        if response.status_code not in [200, 201]:
            print(f"      ⚠️ Erreur création dossier {folder_name}: {response.text}")

    def upload_file(self, local_filepath: str, code: str) -> str | None:
        """
        Upload un fichier vers SharePoint dans le dossier du code.
        
        Args:
            local_filepath: chemin local du fichier à uploader
            code: le code de l'affaire (nom du sous-dossier)
        
        Returns:
            L'URL SharePoint du fichier uploadé, ou None en cas d'erreur
        """
        filename = os.path.basename(local_filepath)
        file_size = os.path.getsize(local_filepath)

        headers = {
            "Authorization": f"Bearer {self.access_token}",
            "Content-Type": "application/octet-stream",
        }

        # Chemin de destination sur SharePoint
        dest_path = f"{SHAREPOINT_UPLOAD_FOLDER}/{code}/{filename}"

        if file_size < 4 * 1024 * 1024:  # < 4 Mo : upload simple
            url = (
                f"https://graph.microsoft.com/v1.0/drives/{self.drive_id}"
                f"/root:/{dest_path}:/content"
            )

            with open(local_filepath, "rb") as f:
                response = requests.put(url, headers=headers, data=f)

        else:  # >= 4 Mo : upload par session (gros fichiers)
            url = (
                f"https://graph.microsoft.com/v1.0/drives/{self.drive_id}"
                f"/root:/{dest_path}:/createUploadSession"
            )

            session_headers = {
                "Authorization": f"Bearer {self.access_token}",
                "Content-Type": "application/json",
            }

            session_response = requests.post(url, headers=session_headers, json={
                "item": {"@microsoft.graph.conflictBehavior": "replace"}
            })

            if session_response.status_code != 200:
                print(f"      ❌ Erreur session upload pour {filename}: {session_response.text}")
                return None

            upload_url = session_response.json()["uploadUrl"]

            # Upload par chunks de 3.2 Mo
            chunk_size = 3_200_000
            with open(local_filepath, "rb") as f:
                chunk_start = 0
                while chunk_start < file_size:
                    chunk_data = f.read(chunk_size)
                    chunk_end = min(chunk_start + len(chunk_data) - 1, file_size - 1)

                    chunk_headers = {
                        "Content-Length": str(len(chunk_data)),
                        "Content-Range": f"bytes {chunk_start}-{chunk_end}/{file_size}",
                    }

                    response = requests.put(upload_url, headers=chunk_headers, data=chunk_data)
                    chunk_start = chunk_end + 1

        if response.status_code in [200, 201]:
            web_url = response.json().get("webUrl", "")
            print(f"      ☁️  Uploadé : {filename}")
            return web_url
        else:
            print(f"      ❌ Erreur upload {filename}: {response.text}")
            return None

    def upload_folder(self, local_folder: str, code: str) -> list[str]:
        """
        Upload tous les fichiers d'un dossier local vers SharePoint.
        
        Args:
            local_folder: chemin du dossier local contenant les fichiers
            code: le code de l'affaire
        
        Returns:
            Liste des URLs SharePoint des fichiers uploadés
        """
        self.create_folder(code)
        uploaded_urls = []

        for filename in os.listdir(local_folder):
            filepath = os.path.join(local_folder, filename)
            if os.path.isfile(filepath):
                url = self.upload_file(filepath, code)
                if url:
                    uploaded_urls.append(url)

        return uploaded_urls

    def delete_folder(self, code: str):
        """Supprime le dossier temporaire d'un code sur SharePoint (nettoyage)."""
        headers = {"Authorization": f"Bearer {self.access_token}"}

        url = (
            f"https://graph.microsoft.com/v1.0/drives/{self.drive_id}"
            f"/root:/{SHAREPOINT_UPLOAD_FOLDER}/{code}"
        )

        response = requests.delete(url, headers=headers)
        if response.status_code == 204:
            print(f"      🗑️  Dossier SharePoint {code} supprimé.")
