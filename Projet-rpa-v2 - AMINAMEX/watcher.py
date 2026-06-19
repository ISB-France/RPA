"""
Watcher — Tourne en arrière-plan et attend les codes envoyés depuis Excel.
Lance le traitement dès qu'un fichier codes.txt apparaît.
Écrit les résultats dans verdicts.csv pour que VBA les relise.

Usage : python watcher.py
(lance ça une fois, laisse tourner, et utilise le bouton Excel)
"""

import time
import os
import csv
import asyncio
import sys

sys.path.insert(0, os.path.dirname(__file__))

CODES_FILE = os.path.join("temp", "codes.txt")
VERDICTS_FILE = os.path.join("temp", "verdicts.csv")
DONE_FLAG = os.path.join("temp", "terminé.txt")


def write_verdicts_csv(results: list[dict]):
    """Écrit les résultats dans un CSV lisible par VBA."""
    with open(VERDICTS_FILE, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=["code", "verdict", "confiance", "commentaire"], delimiter=";")
        writer.writeheader()
        writer.writerows(results)
    print(f"      📊 Résultats écrits dans {VERDICTS_FILE}")


def write_done_flag(total, success, errors):
    """Crée le fichier flag pour signaler à VBA que c'est terminé."""
    with open(DONE_FLAG, "w", encoding="utf-8") as f:
        f.write(f"OK\n")
        f.write(f"total={total}\n")
        f.write(f"success={success}\n")
        f.write(f"errors={errors}\n")
    print(f"      🏁 Flag terminé.txt créé")


def cleanup_flags():
    """Nettoie les fichiers temporaires avant un nouveau lancement."""
    for f in [VERDICTS_FILE, DONE_FLAG]:
        if os.path.exists(f):
            os.remove(f)


def main():
    print("=" * 50)
    print("👀 WATCHER RPA — En attente de codes...")
    print("=" * 50)
    print()
    print("Ce terminal attend que tu cliques le bouton dans Excel.")
    print("Ne le ferme pas !")
    print()

    from main import process_codes_direct

    while True:
        if os.path.exists(CODES_FILE):
            # Lire les codes
            with open(CODES_FILE, "r") as f:
                codes = [line.strip() for line in f if line.strip()]

            # Supprimer le fichier immédiatement
            os.remove(CODES_FILE)

            # Nettoyer les anciens résultats
            cleanup_flags()

            if codes:
                print(f"\n🚀 {len(codes)} code(s) reçu(s) : {', '.join(codes)}")
                print()

                # Lancer le traitement
                try:
                    results = asyncio.run(process_codes_direct(codes))

                    # Écrire les résultats pour VBA
                    write_verdicts_csv(results["verdicts"])
                    write_done_flag(
                        total=results["total"],
                        success=results["success"],
                        errors=results["errors"],
                    )

                except Exception as e:
                    print(f"\n❌ Erreur : {e}")
                    # Écrire un flag d'erreur quand même pour que VBA ne reste pas bloqué
                    write_done_flag(total=len(codes), success=0, errors=len(codes))

                print()
                print("=" * 50)
                print("👀 En attente de nouveaux codes...")
                print("=" * 50)
                print()

        # Vérifier toutes les 2 secondes
        time.sleep(2)


if __name__ == "__main__":
    main()
    
