"""

Script principal — Boucle sur les codes sélectionnés
Télécharge, résume, analyse via Mistral, retourne les résultats.
"""

import asyncio
import sys
import os
import shutil
import time
import argparse
from datetime import datetime
from modules.document_analyzer import build_summary
from modules.mistral_analyzer import analyze_with_mistral, save_verdict

sys.path.insert(0, os.path.dirname(__file__))

from config import DOWNLOAD_DIR
from modules.excel_handler import (
    load_workbook,
    get_codes_from_selection,
    get_all_codes,
    save_workbook,
)
from modules.web_scraper import (
    create_browser,
    login,
    configure_search_list,
    search_code,
    navigate_to_files,
    download_files,
    close_browser,
)

async def reset_to_search_page(context):
    """Ferme tout sauf la page de recherche et revient dessus."""
    
    pages = context.pages
    print(f"\n      🔍 RESET - {len(pages)} pages ouvertes :")
    for idx, p in enumerate(pages):
        print(f"         [{idx}] {p.url}")
    
    search_page = None
    for p in context.pages:
        if "chantiers-amc" in p.url:
            search_page = p
            break
    
    if search_page:
        print(f"      ✅ Page de recherche trouvée : {search_page.url}")
    else:
        print(f"      ⚠️ Page de recherche NON trouvée !")
    
    for p in list(context.pages):
        if p != search_page:
            print(f"      🗑️ Fermeture de : {p.url[:80]}...")
            try:
                await p.close()
                await asyncio.sleep(0.5)
                print(f"         ✅ Fermé")
            except Exception as e:
                print(f"         ❌ Échec : {e}")
    
    pages = context.pages
    print(f"      🔍 APRÈS RESET - {len(pages)} pages restantes :")
    for idx, p in enumerate(pages):
        print(f"         [{idx}] {p.url}")
    
    if search_page and not search_page.is_closed():
        await search_page.bring_to_front()
        await search_page.wait_for_timeout(1000)
        return search_page
    
    page = await context.new_page()
    await page.goto("https://abonnes.attributions-de-marches.com/abonnes/chantiers-amc")
    await page.wait_for_load_state("networkidle")
    await page.wait_for_timeout(2000)
    return page


async def process_codes_direct(codes_list: list[str]):
    """
    Traite une liste de codes en 3 phases :
    1. Téléchargement de tous les documents
    2. Création de tous les résumés
    3. Analyse IA de tous les résumés
    """
    os.makedirs(DOWNLOAD_DIR, exist_ok=True)

    print("=" * 60)
    print("🚀 DÉMARRAGE DU TRAITEMENT")
    print(f"   Heure : {datetime.now().strftime('%H:%M:%S')}")
    print(f"   Codes : {', '.join(codes_list)}")
    print("=" * 60)

    total = len(codes_list)
    success_dl = 0
    no_files = 0
    errors_dl = 0
    codes_downloaded = []

    # =============================================
    # PHASE 1 : TÉLÉCHARGEMENT
    # =============================================
    print(f"\n{'='*60}")
    print(f"PHASE 1/3 — TELECHARGEMENT ({total} codes)")
    print(f"{'='*60}")

    pw, browser, context, page = await create_browser()

    try:
        page = await login(page, context)
        await configure_search_list(page)

        for i, code in enumerate(codes_list):
            print(f"\n--- [{i+1}/{total}] Telechargement : {code} ---")

            try:
                page = await search_code(page, code)
                page = await navigate_to_files(page)
                local_files = await download_files(page, code)

                if local_files:
                    print(f"      {len(local_files)} fichier(s)")
                    codes_downloaded.append(code)
                    success_dl += 1
                else:
                    print(f"      Aucun fichier")
                    no_files += 1

            except Exception as e:
                print(f"      Erreur : {e}")
                errors_dl += 1

            page = await reset_to_search_page(context)

    finally:
        await close_browser(pw, browser)

    print(f"\n   Telechargement termine : {success_dl} OK, {no_files} sans fichiers, {errors_dl} erreurs")

    # =============================================
    # PHASE 2 : RÉSUMÉS
    # =============================================
    print(f"\n{'='*60}")
    print(f"PHASE 2/3 — CREATION DES RESUMES ({len(codes_downloaded)} codes)")
    print(f"{'='*60}")

    codes_with_resume = []

    for i, code in enumerate(codes_downloaded):
        print(f"\n--- [{i+1}/{len(codes_downloaded)}] Resume : {code} ---")
        try:
            summary = build_summary(code, DOWNLOAD_DIR)
            print(f"      {len(summary):,} caracteres")
            codes_with_resume.append(code)
        except Exception as e:
            print(f"      Erreur resume : {e}")

    print(f"\n   Resumes crees : {len(codes_with_resume)}")

    # =============================================
    # PHASE 3 : ANALYSE IA
    # =============================================
    print(f"\n{'='*60}")
    print(f"PHASE 3/3 — ANALYSE IA ({len(codes_with_resume)} codes)")
    print(f"{'='*60}")

    verdicts = []

    for i, code in enumerate(codes_with_resume):
        print(f"\n--- [{i+1}/{len(codes_with_resume)}] Analyse : {code} ---")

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
            print(f"      Erreur IA : {e}")
            verdicts.append({
                "code": code,
                "verdict": "Erreur",
                "confiance": "Faible",
                "commentaire": f"Erreur IA : {str(e)[:100]}",
            })

    # Ajouter les codes sans fichiers
    for code in codes_list:
        if code not in [v["code"] for v in verdicts]:
            verdicts.append({
                "code": code,
                "verdict": "Aucun fichier",
                "confiance": "Faible",
                "commentaire": "Aucun document telecharge.",
            })

    # =============================================
    # NETTOYAGE — suppression des dossiers non interessants
    # =============================================
    VERDICTS_TO_DELETE = ["Non intéressant", "Erreur"]
    deleted_count = 0

    for v in verdicts:
        if v["verdict"] in VERDICTS_TO_DELETE:
            code_dir = os.path.join(DOWNLOAD_DIR, v["code"])
            if os.path.isdir(code_dir):
                try:
                    shutil.rmtree(code_dir)
                    deleted_count += 1
                    print(f"      🗑️ Dossier supprime ({v['verdict']}) : {code_dir}")
                except Exception as e:
                    print(f"      ⚠️ Echec suppression {code_dir} : {e}")

    if deleted_count:
        print(f"\n   Dossiers supprimes : {deleted_count}")

    # =============================================
    # RÉSUMÉ FINAL
    # =============================================
    print(f"\n{'='*60}")
    print("RESUME FINAL")
    print(f"{'='*60}")
    print(f"   Total          : {total}")
    print(f"   Telecharges    : {success_dl}")
    print(f"   Sans fichiers  : {no_files}")
    print(f"   Erreurs DL     : {errors_dl}")
    print(f"   Resumes crees  : {len(codes_with_resume)}")
    print(f"   Verdicts IA    : {len([v for v in verdicts if v['verdict'] not in ['Erreur', 'Aucun fichier']])}")
    print(f"   Heure fin      : {datetime.now().strftime('%H:%M:%S')}")
    print(f"{'='*60}")

    return {
        "total": total,
        "success": success_dl,
        "errors": errors_dl,
        "verdicts": verdicts,
    }


async def process_all(input_filepath: str, selection_file: str = None):
    """Traite les codes depuis un fichier Excel."""
    os.makedirs(DOWNLOAD_DIR, exist_ok=True)

    print("=" * 60)
    print("🚀 DÉMARRAGE DU TRAITEMENT")
    print(f"   Heure : {datetime.now().strftime('%H:%M:%S')}")
    print("=" * 60)

    wb, ws = load_workbook(input_filepath)

    if selection_file and os.path.exists(selection_file):
        codes = get_codes_from_selection(ws, selection_file)
    else:
        codes = get_all_codes(ws)

    if not codes:
        print("❌ Aucun code à traiter.")
        return {"total": 0, "success": 0, "errors": 0, "verdicts": []}

    codes_list = [entry["code"] for entry in codes]
    return await process_codes_direct(codes_list)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("excel_file", nargs="?", default=None, help="Fichier Excel")
    parser.add_argument("--selection", help="Fichier de sélection (lignes)", default=None)
    parser.add_argument("--codes", nargs="+", help="Codes en ligne de commande")
    parser.add_argument("--codes-file", help="Fichier contenant les codes", default=None)
    args = parser.parse_args()

    if args.codes:
        result = asyncio.run(process_codes_direct(args.codes))
    elif args.codes_file:
        with open(args.codes_file, "r") as f:
            codes = [line.strip() for line in f if line.strip()]
        result = asyncio.run(process_codes_direct(codes))
    elif args.excel_file:
        if not os.path.exists(args.excel_file):
            print(f"❌ Fichier introuvable : {args.excel_file}")
            sys.exit(1)
        result = asyncio.run(process_all(args.excel_file, args.selection))
    else:
        print("Usage :")
        print("  python main.py --codes 586290 586291")
        print("  python main.py --codes-file selection.txt")
        print("  python main.py tableau.xlsx --selection selection.txt")
        sys.exit(1)

    # Afficher les verdicts
    if result["verdicts"]:
        print("\n📋 VERDICTS :")
        for v in result["verdicts"]:
            print(f"   {v['code']} → {v['verdict']} ({v['confiance']}%) — {v['commentaire'][:60]}...")

    sys.exit(0 if result["errors"] == 0 else 1)


if __name__ == "__main__":
    main()
