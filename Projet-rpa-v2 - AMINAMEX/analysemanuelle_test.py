"""
Analyse manuelle — Retraite les résumés déjà téléchargés sans re-télécharger.
Lit les _resume_{code}.txt dans DOWNLOAD_DIR et écrit le CSV dans temp/.

Usage :
    python analysemanuelle_test.py                  → tous les dossiers dans downloads/
    python analysemanuelle_test.py 538286 544113    → codes spécifiques
"""

import os
import sys
import csv
import time
from datetime import datetime

# Ajuste le path pour accéder aux modules du projet
sys.path.insert(0, os.path.dirname(__file__))

from config import DOWNLOAD_DIR
from modules.mistral_analyzer import analyze_with_mistral, save_verdict

# ============================================================
# CONFIG
# ============================================================
TEMP_DIR = "temp"
VERDICTS_FILE = os.path.join(TEMP_DIR, "verdicts.csv")
DELAI_ENTRE_REQUETES = 2.5  # secondes (limite 0.42 req/s sur mistral-medium-2508)


# ============================================================
# HELPERS
# ============================================================
def get_codes_disponibles() -> list[str]:
    """Retourne tous les codes qui ont un _resume_{code}.txt dans downloads/."""
    codes = []
    if not os.path.exists(DOWNLOAD_DIR):
        print(f"❌ Dossier introuvable : {DOWNLOAD_DIR}")
        return codes
    for entry in sorted(os.scandir(DOWNLOAD_DIR), key=lambda e: e.name):
        if entry.is_dir():
            resume_path = os.path.join(entry.path, f"_resume_{entry.name}.txt")
            if os.path.exists(resume_path):
                codes.append(entry.name)
    return codes


def write_verdicts_csv(results: list[dict]):
    """Écrit les résultats dans temp/verdicts.csv (format identique au watcher)."""
    os.makedirs(TEMP_DIR, exist_ok=True)
    with open(VERDICTS_FILE, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["code", "verdict", "confiance", "commentaire"],
            delimiter=";"
        )
        writer.writeheader()
        writer.writerows(results)
    print(f"\n📊 CSV écrit : {os.path.abspath(VERDICTS_FILE)}")


# ============================================================
# MAIN
# ============================================================
def main():
    # Déterminer les codes à traiter
    if len(sys.argv) > 1:
        codes = sys.argv[1:]
        print(f"🎯 Mode manuel — codes : {', '.join(codes)}")
    else:
        codes = get_codes_disponibles()
        print(f"🔍 Mode automatique — {len(codes)} résumé(s) trouvé(s) dans {DOWNLOAD_DIR}/")

    if not codes:
        print("❌ Aucun résumé à analyser.")
        sys.exit(1)

    # Vérifier que les résumés existent
    codes_valides = []
    for code in codes:
        resume_path = os.path.join(DOWNLOAD_DIR, code, f"_resume_{code}.txt")
        if os.path.exists(resume_path):
            codes_valides.append(code)
        else:
            print(f"   ⚠️ Résumé introuvable pour {code} — ignoré")

    if not codes_valides:
        print("❌ Aucun résumé valide trouvé.")
        sys.exit(1)

    print(f"\n{'='*60}")
    print(f"🚀 ANALYSE MANUELLE — {len(codes_valides)} affaire(s)")
    print(f"   Heure : {datetime.now().strftime('%H:%M:%S')}")
    print(f"{'='*60}")

    verdicts = []
    total = len(codes_valides)

    for i, code in enumerate(codes_valides):
        print(f"\n--- [{i+1}/{total}] Code : {code} ---")

        try:
            result = analyze_with_mistral(code, DOWNLOAD_DIR)
            save_verdict(code, DOWNLOAD_DIR, result)

            verdicts.append({
                "code": code,
                "verdict": result["verdict"],
                "confiance": result["confiance"],
                "commentaire": result["commentaire"],
            })

        except Exception as e:
            print(f"   ❌ Erreur inattendue : {e}")
            verdicts.append({
                "code": code,
                "verdict": "Erreur",
                "confiance": "Faible",
                "commentaire": f"Erreur : {str(e)[:100]}",
            })

        # Respecter la limite de débit Mistral (0.42 req/s)
        if i < total - 1:
            time.sleep(DELAI_ENTRE_REQUETES)

    # Écrire le CSV
    write_verdicts_csv(verdicts)

    # Résumé final
    print(f"\n{'='*60}")
    print("📋 RÉSULTATS")
    print(f"{'='*60}")
    for v in verdicts:
        emoji = {"Intéressant": "🟢", "À revérifier": "🟡", "Non intéressant": "🔴"}.get(v["verdict"], "⚪")
        print(f"   {emoji} {v['code']} → {v['verdict']} ({v['confiance']}) — {v['commentaire'][:70]}...")

    print(f"\n   Heure fin : {datetime.now().strftime('%H:%M:%S')}")
    print(f"{'='*60}")


if __name__ == "__main__":
    main()