"""
Extraction et condensation des documents téléchargés.
Sépare les fichiers en deux catégories :
  - CCTP / DPGF / Excel  → résumé texte pour Phase 1 (analyse Mistral)
  - Plans techniques      → extraction structurée pour Phase 2 (si "À revérifier")
"""

import os
import re
import pdfplumber
import pandas as pd

# PyMuPDF pour extraction texte des plans (meilleur sur PDF vectoriels)
try:
    import fitz
    HAS_FITZ = True
except ImportError:
    HAS_FITZ = False
    print("      PyMuPDF non installe — extraction plans desactivee")


# ============================================================
# CLASSIFICATION DES FICHIERS
# ============================================================

# Mots-clés pour identifier les documents texte (CCTP, DPGF, etc.)
DOC_KEYWORDS = [
    "cctp", "dpgf", "prix", "descriptif", "cahier", "technique",
    "lot", "marche", "bpu", "dqe", "notice", "rapport",
    "devis", "quantit", "bordereau", "memoire",
    "rc", "reglement", "acte", "engagement",
]

# Mots-clés pour identifier les plans structurels
PLAN_KEYWORDS = [
    "charpente", "structure", "chr", "str",
    "plancher", "plh", "plc",
    "coupe", "elevation", "elev",
    "ossature", "mob",
    "detail", "det",
    "facade",
    "plan",
]

# Mots-clés d'exclusion (ni doc ni plan utile)
EXCLUDE_KEYWORDS = [
    "vrd", "terrain", "assainissement",
    "electricite", "plomberie", "cvc", "chauffage",
    "serrurerie", "peinture", "carrelage",
]


def classify_files(code: str, download_dir: str) -> dict:
    """Classe les fichiers d'un chantier en catégories.

    Retourne :
    {
        "docs": [filepath, ...],     # CCTP, DPGF, docs texte
        "excel": [filepath, ...],    # Fichiers Excel (DPGF quantitatif)
        "plans": [filepath, ...],    # Plans techniques structurels
        "excluded": [filepath, ...], # Fichiers ignorés
        "unknown": [filepath, ...],  # Non classifiés → inclus dans docs par défaut
    }
    """
    code_dir = os.path.join(download_dir, code)
    if not os.path.exists(code_dir):
        return {"docs": [], "excel": [], "plans": [], "excluded": [], "unknown": []}

    result = {"docs": [], "excel": [], "plans": [], "excluded": [], "unknown": []}

    for filename in sorted(os.listdir(code_dir)):
        filepath = os.path.join(code_dir, filename)

        # Ignorer les fichiers système et les résumés/verdicts existants
        if filename.startswith("_") or not os.path.isfile(filepath):
            continue

        ext = os.path.splitext(filename.lower())[1]
        name_lower = filename.lower()

        # Ignorer les fichiers trop lourds (> 10 Mo)
        file_size = os.path.getsize(filepath)
        if file_size > 10 * 1024 * 1024:
            print(f"         Skip ({file_size // 1024 // 1024} Mo) : {filename}")
            result["excluded"].append(filepath)
            continue

        # Excel → toujours catégorie DPGF
        if ext in [".xlsx", ".xls"]:
            result["excel"].append(filepath)
            continue

        # Seuls les PDF sont pertinents au-delà
        if ext != ".pdf":
            result["excluded"].append(filepath)
            continue

        # Exclure les lots non pertinents
        if any(kw in name_lower for kw in EXCLUDE_KEYWORDS):
            result["excluded"].append(filepath)
            continue

        # Classifier : doc texte ou plan ?
        is_doc = any(kw in name_lower for kw in DOC_KEYWORDS)
        is_plan = any(kw in name_lower for kw in PLAN_KEYWORDS)

        if is_doc and not is_plan:
            result["docs"].append(filepath)
        elif is_plan and not is_doc:
            # Vérifier taille minimale pour un plan (> 50 KB)
            if file_size > 50_000:
                result["plans"].append(filepath)
            else:
                result["docs"].append(filepath)
        elif is_doc and is_plan:
            # Ambiguë (ex: "cctp-charpente.pdf") → doc texte prioritaire
            result["docs"].append(filepath)
        else:
            # Non classifié → inclure dans docs par défaut
            # (mieux d'avoir trop de contexte que de rater un CCTP)
            result["unknown"].append(filepath)
            result["docs"].append(filepath)

    return result


# ============================================================
# PHASE 1 : EXTRACTION CCTP / DPGF
# ============================================================

def extract_pdf_text(filepath: str, max_pages: int = 50) -> str:
    """Extrait le texte d'un PDF (pdfplumber — adapté aux docs texte)."""
    text_parts = []
    try:
        with pdfplumber.open(filepath) as pdf:
            for i, page in enumerate(pdf.pages[:max_pages]):
                page_text = page.extract_text()
                if page_text:
                    text_parts.append(page_text.strip())
    except Exception as e:
        return f"[Erreur lecture PDF : {e}]"
    return "\n".join(text_parts)


def extract_excel_data(filepath: str) -> str:
    """Extrait les données d'un fichier Excel en texte lisible."""
    try:
        xls = pd.ExcelFile(filepath)
        all_parts = []

        for sheet_name in xls.sheet_names:
            df = pd.read_excel(xls, sheet_name=sheet_name)

            if df.empty:
                continue

            df = df.dropna(how="all").dropna(axis=1, how="all")

            if df.empty:
                continue

            part = f"[Feuille : {sheet_name}]\n"
            part += df.to_string(index=False, max_rows=None)
            all_parts.append(part)

        return "\n\n".join(all_parts)
    except Exception as e:
        return f"[Erreur lecture Excel : {e}]"


def build_summary(code: str, download_dir: str) -> str:
    """Construit le résumé CCTP/DPGF pour Phase 1.

    Ne traite QUE les documents texte et Excel (pas les plans).
    Les plans sont réservés pour Phase 2 via extract_plans().
    """
    classification = classify_files(code, download_dir)
    code_dir = os.path.join(download_dir, code)

    n_docs = len(classification["docs"])
    n_excel = len(classification["excel"])
    n_plans = len(classification["plans"])
    n_excluded = len(classification["excluded"])

    print(f"      Classification: {n_docs} docs, {n_excel} excel, "
          f"{n_plans} plans, {n_excluded} exclus")

    pdf_sections = []
    excel_sections = []

    # Extraire les documents texte (CCTP, DPGF, etc.)
    for filepath in classification["docs"]:
        filename = os.path.basename(filepath)
        print(f"         📕 Doc : {filename}")
        raw_text = extract_pdf_text(filepath)
        if raw_text and not raw_text.startswith("[Erreur"):
            pdf_sections.append(f"--- {filename} ---\n{raw_text}")
        else:
            pdf_sections.append(f"--- {filename} ---\n{raw_text}")

    # Extraire les fichiers Excel (DPGF quantitatif)
    for filepath in classification["excel"]:
        filename = os.path.basename(filepath)
        print(f"         📊 Excel : {filename}")
        raw_data = extract_excel_data(filepath)
        if raw_data and not raw_data.startswith("[Erreur"):
            excel_sections.append(f"--- {filename} ---\n{raw_data}")
        else:
            excel_sections.append(f"--- {filename} ---\n{raw_data}")

    # Assembler le résumé
    summary_parts = [f"=== CHANTIER {code} ===\n"]

    if pdf_sections:
        summary_parts.append("--- DOCUMENTS PDF (CCTP/DPGF) ---")
        summary_parts.extend(pdf_sections)

    if excel_sections:
        summary_parts.append("\n--- DONNÉES QUANTITATIVES (Excel/DPGF) ---")
        summary_parts.extend(excel_sections)

    if not pdf_sections and not excel_sections:
        summary_parts.append("[Aucun document CCTP/DPGF extractible]")

    # Mentionner les plans disponibles (info pour Phase 2)
    if classification["plans"]:
        plan_names = [os.path.basename(p) for p in classification["plans"]]
        summary_parts.append(f"\n--- PLANS DISPONIBLES ({n_plans}) ---")
        summary_parts.append("(non inclus ici — analysés séparément si nécessaire)")
        for name in plan_names:
            summary_parts.append(f"  - {name}")

    summary = "\n\n".join(summary_parts)

    # Sauvegarder
    summary_path = os.path.join(code_dir, f"_resume_{code}.txt")
    with open(summary_path, "w", encoding="utf-8") as f:
        f.write(summary)
    print(f"      ✅ Résumé CCTP/DPGF sauvegardé : _resume_{code}.txt ({len(summary):,} car.)")

    return summary


# ============================================================
# PHASE 2 : EXTRACTION STRUCTURÉE DES PLANS
# ============================================================

# Produits cibles et leurs variantes textuelles
PRODUCT_KEYWORDS = {
    "BLC": [
        "lamellé collé", "lamellé-collé", "lamelle colle", "lamelle-colle",
        "blc", " lc ", "gl24", "gl28", "gl32", "gl36",
        "bois lamellé", "bois lamelle",
    ],
    "CLT": [
        "lamellé croisé", "lamellé-croisé", "lamelle croise", "lamelle-croise",
        "clt", "bois lamellé-croisé", "bois lamelle croise",
        "cross laminated",
    ],
    "LVL": [
        "lamibois", "lvl", "laminated veneer",
        "kerto",
    ],
    "Poutre en I": [
        "poutre en i", "poutres en i",
        "steico", "finnjoist",
    ],
}

# Mots-clés bois local (→ Non intéressant)
LOCAL_WOOD_KEYWORDS = [
    "bois de france", "bois français", "bois local", "bois régional",
    "circuit court", "filière locale", "bois des alpes",
    "origine france", "provenance locale",
]

# Patterns quantités
VOLUME_PATTERNS = [
    re.compile(r'(\d+[.,]?\d*)\s*m[³3]', re.IGNORECASE),
    re.compile(r'(\d+[.,]?\d*)\s*ml\b', re.IGNORECASE),
    re.compile(r'(\d+[.,]?\d*)\s*m[²2]\b', re.IGNORECASE),
]

# Pattern sections (ex: 16x40, 140x280, 10x32HT)
SECTION_PATTERN = re.compile(
    r'(\d{2,4})\s*[xX×]\s*(\d{2,4})\s*(HT|ht)?', re.IGNORECASE
)


def _extract_plan_text_fitz(plan_path: str, max_pages: int = 5) -> dict:
    """Extrait et structure le texte d'un plan PDF via PyMuPDF.

    Retourne un dict structuré avec produits, sections, quantités, alertes.
    """
    filename = os.path.basename(plan_path)
    result = {
        "filename": filename,
        "products": {k: [] for k in PRODUCT_KEYWORDS},
        "sections": [],
        "quantities": [],
        "local_alerts": [],
        "legend_entries": [],
        "is_scanned": False,
        "scanned_pages": [],
        "total_text_length": 0,
        "nb_pages": 0,
    }

    try:
        doc = fitz.open(plan_path)
        nb_pages = min(len(doc), max_pages)
        result["nb_pages"] = len(doc)

        for page_num in range(nb_pages):
            text = doc[page_num].get_text()
            result["total_text_length"] += len(text.strip())

            # Page scannée ?
            if len(text.strip()) < 100:
                result["scanned_pages"].append(page_num)
                continue

            for line in text.split("\n"):
                line_stripped = line.strip()
                if not line_stripped or len(line_stripped) < 3:
                    continue

                line_lower = line_stripped.lower()

                # Produits cibles
                for product_type, keywords in PRODUCT_KEYWORDS.items():
                    for kw in keywords:
                        if kw in line_lower:
                            entry = {
                                "line": line_stripped[:200],
                                "page": page_num + 1,
                                "keyword": kw,
                            }
                            if not any(e["line"] == entry["line"]
                                       for e in result["products"][product_type]):
                                result["products"][product_type].append(entry)
                            break

                # Sections dimensionnelles
                for match in SECTION_PATTERN.findall(line_stripped):
                    dim1, dim2, ht = match
                    section_str = f"{dim1}x{dim2}{'HT' if ht else ''}"
                    entry = {
                        "section": section_str,
                        "context": line_stripped[:200],
                        "page": page_num + 1,
                    }
                    if not any(e["section"] == section_str and e["context"] == entry["context"]
                              for e in result["sections"]):
                        result["sections"].append(entry)

                # Quantités (m³, ml, m²)
                for pattern in VOLUME_PATTERNS:
                    for qty in pattern.findall(line_stripped):
                        result["quantities"].append({
                            "value": qty.replace(",", "."),
                            "context": line_stripped[:200],
                            "page": page_num + 1,
                        })

                # Alertes bois local
                for kw in LOCAL_WOOD_KEYWORDS:
                    if kw in line_lower:
                        if line_stripped[:200] not in result["local_alerts"]:
                            result["local_alerts"].append(line_stripped[:200])
                        break

                # Entrées de légende (produit + description)
                if any(prod_kw in line_lower
                       for prod_kws in PRODUCT_KEYWORDS.values()
                       for prod_kw in prod_kws):
                    if any(desc in line_lower for desc in [
                        "poutre", "mur", "plancher", "panneau", "poteau",
                        "section", "épaisseur", "epaisseur", "profilé",
                    ]):
                        if line_stripped[:200] not in result["legend_entries"]:
                            result["legend_entries"].append(line_stripped[:200])

        doc.close()

        if result["total_text_length"] < 200:
            result["is_scanned"] = True

    except Exception as e:
        print(f"            Erreur extraction {filename}: {e}")
        result["is_scanned"] = True

    return result


def _compute_indicators(extractions: list) -> dict:
    """Calcule les indicateurs d'envergure à partir des extractions.

    Ces indicateurs aident Mistral à juger l'importance de l'affaire
    sans avoir besoin de calculer un volume exact.
    """
    indicators = {
        "total_plans": len(extractions),
        "scanned_plans": sum(1 for e in extractions if e["is_scanned"]),
        "products_summary": {},       # {type: {mentions, plans_present, sections}}
        "total_product_mentions": 0,
        "distinct_sections": set(),
        "largest_sections": [],       # Les plus grosses sections trouvées
        "has_quantities": False,
        "coverage": [],               # Types de plans présents
        "missing_coverage": [],       # Types de plans potentiellement manquants
    }

    # Analyser par type de produit
    for product_type in PRODUCT_KEYWORDS:
        all_mentions = []
        plans_with_product = set()

        for ext in extractions:
            mentions = ext["products"][product_type]
            if mentions:
                all_mentions.extend(mentions)
                plans_with_product.add(ext["filename"])

        if all_mentions:
            unique = list({m["line"]: m for m in all_mentions}.values())
            indicators["products_summary"][product_type] = {
                "mentions": len(unique),
                "plans_present": len(plans_with_product),
                "plan_names": list(plans_with_product),
            }
            indicators["total_product_mentions"] += len(unique)

    # Sections : tailles et variété
    for ext in extractions:
        for s in ext["sections"]:
            indicators["distinct_sections"].add(s["section"])

    # Trier les sections par "taille" (produit des deux dimensions)
    section_sizes = []
    for s_str in indicators["distinct_sections"]:
        match = SECTION_PATTERN.match(s_str)
        if match:
            d1, d2, _ = match.groups()
            area = int(d1) * int(d2)
            section_sizes.append((area, s_str))
    section_sizes.sort(reverse=True)
    indicators["largest_sections"] = [s[1] for s in section_sizes[:5]]
    indicators["distinct_sections"] = len(indicators["distinct_sections"])

    # Quantités
    for ext in extractions:
        if ext["quantities"]:
            indicators["has_quantities"] = True
            break

    # Couverture des plans
    plan_types_found = set()
    all_filenames = [ext["filename"].lower() for ext in extractions]
    coverage_map = {
        "charpente": ["charpente", "chr"],
        "plancher": ["plancher", "plh", "plc"],
        "coupe": ["coupe"],
        "ossature": ["ossature", "mob"],
        "facade": ["facade"],
        "structure": ["structure", "str"],
        "detail": ["detail", "det"],
    }

    for plan_type, keywords in coverage_map.items():
        for fn in all_filenames:
            if any(kw in fn for kw in keywords):
                plan_types_found.add(plan_type)
                break

    indicators["coverage"] = sorted(plan_types_found)

    # Évaluer ce qui pourrait manquer
    # Si on a trouvé du BLC mais pas de plan charpente → manque potentiel
    if "BLC" in indicators["products_summary"]:
        if "charpente" not in plan_types_found and "structure" not in plan_types_found:
            indicators["missing_coverage"].append("charpente/structure (BLC détecté mais pas de plan dédié)")
    if "CLT" in indicators["products_summary"]:
        if "plancher" not in plan_types_found and "structure" not in plan_types_found:
            indicators["missing_coverage"].append("plancher/structure (CLT détecté mais pas de plan dédié)")

    return indicators


def _format_plans_for_mistral(extractions: list) -> str:
    """Formate les résultats d'extraction en texte structuré pour Mistral.

    Inclut un bloc d'indicateurs d'envergure pour aider Mistral à juger
    l'importance de l'affaire sans calculer de volume exact.
    """
    indicators = _compute_indicators(extractions)

    lines = []
    lines.append("=== ANALYSE DES PLANS TECHNIQUES ===\n")

    # ── Résumé global ──
    lines.append(f"Plans analysés: {indicators['total_plans']} "
                 f"(dont {indicators['scanned_plans']} scannés/illisibles)")
    lines.append(f"Types de plans présents: {', '.join(indicators['coverage']) or 'non identifiés'}")
    if indicators["missing_coverage"]:
        lines.append(f"⚠️  Plans potentiellement manquants: {'; '.join(indicators['missing_coverage'])}")
    lines.append("")

    # ── Alertes bois local (prioritaire) ──
    all_local = []
    for ext in extractions:
        all_local.extend(ext["local_alerts"])
    if all_local:
        lines.append("*** ALERTE BOIS LOCAL ***")
        for alert in list(dict.fromkeys(all_local))[:5]:
            lines.append(f"  -> {alert}")
        lines.append("")

    # ── Indicateurs d'envergure ──
    lines.append("INDICATEURS D'ENVERGURE:")
    lines.append(f"  Mentions totales produits cibles: {indicators['total_product_mentions']}")
    lines.append(f"  Types de produits détectés: {', '.join(indicators['products_summary'].keys()) or 'aucun'}")
    lines.append(f"  Sections distinctes: {indicators['distinct_sections']}")
    if indicators["largest_sections"]:
        lines.append(f"  Plus grosses sections: {', '.join(indicators['largest_sections'])}")
    lines.append(f"  Quantités explicites (m³/ml/m²): {'oui' if indicators['has_quantities'] else 'non'}")

    for ptype, pdata in indicators["products_summary"].items():
        lines.append(f"  {ptype}: {pdata['mentions']} mentions dans {pdata['plans_present']} plan(s) "
                     f"({', '.join(pdata['plan_names'][:3])})")
    lines.append("")

    # ── Produits par type (détail) ──
    lines.append("DETAIL DES MENTIONS PAR PRODUIT:")
    any_product = False

    for product_type in PRODUCT_KEYWORDS:
        all_mentions = []
        for ext in extractions:
            for m in ext["products"][product_type]:
                all_mentions.append(m)

        if all_mentions:
            any_product = True
            unique = list({m["line"]: m for m in all_mentions}.values())
            lines.append(f"\n  {product_type} ({len(unique)} mention(s)):")
            for m in unique[:15]:
                lines.append(f"    [{m['page']}] {m['line']}")

    if not any_product:
        lines.append("  AUCUN produit cible détecté.")
    lines.append("")

    # ── Sections ──
    all_sections = []
    for ext in extractions:
        all_sections.extend(ext["sections"])

    if all_sections:
        groups = {}
        for s in all_sections:
            groups.setdefault(s["section"], []).append(s)

        lines.append(f"SECTIONS DETECTEES ({len(groups)} différentes):")
        for section, entries in sorted(groups.items()):
            ctx = list({e["context"] for e in entries})
            lines.append(f"  {section} ({len(entries)}x): {ctx[0][:120]}")
        lines.append("")

    # ── Quantités ──
    all_qty = []
    for ext in extractions:
        all_qty.extend(ext["quantities"])

    if all_qty:
        lines.append(f"QUANTITES/VOLUMES ({len(all_qty)} mentions):")
        for q in all_qty[:20]:
            lines.append(f"  [p{q['page']}] {q['context']}")
    else:
        lines.append("AUCUNE QUANTITE EXPLICITE (m³, ml, m²) dans les plans.")
    lines.append("")

    # ── Légendes ──
    all_legends = []
    for ext in extractions:
        all_legends.extend(ext["legend_entries"])
    if all_legends:
        unique_legends = list(dict.fromkeys(all_legends))
        lines.append(f"LEGENDE ({len(unique_legends)} entrées pertinentes):")
        for leg in unique_legends[:10]:
            lines.append(f"  {leg}")
        lines.append("")

    # ── Fichiers ──
    lines.append("FICHIERS ANALYSES:")
    for ext in extractions:
        status = "SCANNE" if ext["is_scanned"] else f"{ext['nb_pages']} pages"
        n = sum(len(v) for v in ext["products"].values())
        lines.append(f"  - {ext['filename']} ({status}, {n} mentions produits)")

    lines.append("\n=== FIN ANALYSE PLANS ===")

    return "\n".join(lines)


def extract_plans(code: str, download_dir: str) -> dict:
    """Extrait et structure le contenu des plans techniques.

    Appelé uniquement si Phase 1 retourne "À revérifier".

    Retourne :
    {
        "structured_text": str,       # Texte formaté pour Mistral Phase 2
        "extractions": list,          # Données brutes par plan
        "scanned_pages": list,        # (path, page_num) pour fallback vision
        "has_products": bool,         # Au moins un produit cible trouvé
    }
    """
    if not HAS_FITZ:
        return {
            "structured_text": "[PyMuPDF non installé — extraction plans impossible]",
            "extractions": [],
            "scanned_pages": [],
            "has_products": False,
        }

    classification = classify_files(code, download_dir)
    plans = classification["plans"]

    if not plans:
        print(f"      Aucun plan identifié pour ce chantier")
        return {
            "structured_text": "[Aucun plan technique trouvé]",
            "extractions": [],
            "scanned_pages": [],
            "has_products": False,
        }

    print(f"      Extraction texte de {len(plans)} plan(s)...")

    extractions = []
    all_scanned = []

    for plan_path in plans:
        ext = _extract_plan_text_fitz(plan_path)
        extractions.append(ext)

        n_products = sum(len(v) for v in ext["products"].values())
        n_sections = len(ext["sections"])
        n_qty = len(ext["quantities"])
        tag = " [SCANNE]" if ext["is_scanned"] else ""

        print(f"         {ext['filename']}: {n_products} produits, "
              f"{n_sections} sections, {n_qty} quantites{tag}")

        for pg in ext["scanned_pages"]:
            all_scanned.append((plan_path, pg))

    # Formater pour Mistral
    structured_text = _format_plans_for_mistral(extractions)

    has_products = any(
        any(ext["products"][p] for p in ext["products"])
        for ext in extractions
    )

    # Sauvegarder pour debug
    code_dir = os.path.join(download_dir, code)
    plans_path = os.path.join(code_dir, f"_plans_{code}.txt")
    with open(plans_path, "w", encoding="utf-8") as f:
        f.write(structured_text)
    print(f"      ✅ Extraction plans sauvegardée : _plans_{code}.txt ({len(structured_text):,} car.)")

    return {
        "structured_text": structured_text,
        "extractions": extractions,
        "scanned_pages": all_scanned,
        "has_products": has_products,
    }