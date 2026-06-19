"""
Module de lecture du tableau Excel.
Lit les codes des lignes sélectionnées (passées via le fichier selection.txt).
"""

import openpyxl
from config import EXCEL_CONFIG


def load_workbook(filepath: str):
    """Charge le fichier Excel et retourne le workbook + la feuille active."""
    wb = openpyxl.load_workbook(filepath)
    ws = wb.active
    return wb, ws


def get_codes_from_selection(ws, selection_file: str) -> list[dict]:
    """
    Lit le fichier de sélection et récupère les codes correspondants.
    
    Le fichier selection.txt contient les numéros de lignes (un par ligne).
    Pour chaque ligne, on lit UNIQUEMENT la valeur de la colonne du code.
    
    Retourne une liste de {"row": int, "code": str}
    """
    codes = []
    code_col = EXCEL_CONFIG["code_column"]

    # Lire les numéros de lignes depuis le fichier de sélection
    with open(selection_file, "r") as f:
        selected_rows = [int(line.strip()) for line in f if line.strip().isdigit()]

    for row in sorted(selected_rows):
        cell_value = ws[f"{code_col}{row}"].value
        if cell_value is not None:
            codes.append({
                "row": row,
                "code": str(cell_value).strip(),
            })

    print(f"✅ {len(codes)} codes sélectionnés à traiter.")
    return codes


def get_all_codes(ws) -> list[dict]:
    """
    Lit TOUS les codes du tableau (mode sans sélection).
    Fallback si pas de fichier de sélection.
    """
    codes = []
    col = EXCEL_CONFIG["code_column"]
    row = EXCEL_CONFIG["start_row"]

    while ws[f"{col}{row}"].value is not None:
        codes.append({
            "row": row,
            "code": str(ws[f"{col}{row}"].value).strip(),
        })
        row += 1

    print(f"✅ {len(codes)} codes trouvés dans le tableau.")
    return codes


def save_workbook(wb, filepath: str):
    """Sauvegarde le fichier Excel."""
    wb.save(filepath)
    print(f"💾 Fichier sauvegardé : {filepath}")
