"""
Analyse IA des résumés de chantiers via l'API Mistral.

Phase 1 : Lit le _resume_{code}.txt (CCTP/DPGF) et retourne un verdict.
Phase 2 : Si verdict = "À revérifier", analyse les plans via extraction texte
           (document_analyzer.extract_plans) et tranche sur l'envergure.
"""

import os
import re
import json
import time
from mistralai.client import Mistral
from dotenv import load_dotenv

load_dotenv()


# ============================================================
# TRACKING DES TOKENS
# ============================================================
TOKEN_STATS = {
    "phase_1_texte": {"prompt": 0, "completion": 0, "total": 0, "timestamp": None},
    "phase_2_plans": {"prompt": 0, "completion": 0, "total": 0, "timestamp": None},
    "start_time": None,
}


def log_token_usage(step_name: str, usage_data: dict, timestamp: float = None):
    """Enregistre l'utilisation des tokens pour une étape donnée."""
    if timestamp is None:
        timestamp = time.time()

    prompt_tokens = usage_data.get("prompt_tokens", 0)
    completion_tokens = usage_data.get("completion_tokens", 0)
    total_tokens = usage_data.get("total_tokens", 0)

    print(f"         [TOKENS] {step_name}: {total_tokens:,} tokens "
          f"(prompt: {prompt_tokens:,}, completion: {completion_tokens:,})")

    return {
        "prompt": prompt_tokens,
        "completion": completion_tokens,
        "total": total_tokens,
        "timestamp": timestamp,
    }


def print_token_report():
    """Affiche un rapport détaillé de la consommation de tokens."""
    if TOKEN_STATS["start_time"] is None:
        return

    total_duration = time.time() - TOKEN_STATS["start_time"]

    print("\n" + "=" * 70)
    print("RAPPORT DE CONSOMMATION DE TOKENS")
    print("=" * 70)

    total_tokens = 0

    # Phase 1
    if TOKEN_STATS["phase_1_texte"]["total"] > 0:
        p1 = TOKEN_STATS["phase_1_texte"]
        print(f"\nPhase 1 - Analyse texte (CCTP/DPGF):")
        print(f"  Tokens: {p1['total']:,} (prompt: {p1['prompt']:,}, completion: {p1['completion']:,})")
        total_tokens += p1["total"]

    # Phase 2
    if TOKEN_STATS["phase_2_plans"]["total"] > 0:
        p2 = TOKEN_STATS["phase_2_plans"]
        print(f"\nPhase 2 - Synthèse plans:")
        print(f"  Tokens: {p2['total']:,} (prompt: {p2['prompt']:,}, completion: {p2['completion']:,})")
        total_tokens += p2["total"]

    # Total
    print(f"\n{'─' * 70}")
    print(f"TOTAL: {total_tokens:,} tokens en {total_duration:.1f}s")

    if total_duration > 0:
        tokens_per_min = (total_tokens / total_duration) * 60
        print(f"Taux: {tokens_per_min:,.0f} tokens/minute")

        limit = 356250
        if tokens_per_min > limit:
            print(f"⚠️  DÉPASSEMENT de la limite ({limit:,} tokens/min)")
        else:
            margin = limit - tokens_per_min
            print(f"✅ Sous la limite ({limit:,} tokens/min) — marge {margin:,.0f}")

    print("=" * 70 + "\n")


# ============================================================
# RETRY AVEC BACKOFF EXPONENTIEL
# ============================================================
def mistral_api_call_with_retry(client, model, messages, temperature, max_tokens, max_retries=3):
    """Appel API Mistral avec retry automatique.

    Gère :
    - Erreur 429 (rate limit) : backoff 60s, 120s, 240s
    - Erreur réseau (getaddrinfo) : même backoff (micro-coupure VPN/Wi-Fi)
    """
    for attempt in range(max_retries):
        try:
            response = client.chat.complete(
                model=model,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
            )
            return response
        except Exception as e:
            error_str = str(e)

            # Erreurs retryables : rate limit OU coupure réseau
            is_retryable = (
                "429" in error_str
                or "rate" in error_str.lower()
                or "getaddrinfo" in error_str
                or "connection" in error_str.lower()
            )

            if is_retryable and attempt < max_retries - 1:
                wait_time = 60 * (2 ** attempt)  # 60s, 120s, 240s
                print(f"            Erreur retryable, retry dans {wait_time}s "
                      f"(tentative {attempt + 1}/{max_retries})...")
                time.sleep(wait_time)
                continue
            else:
                if is_retryable:
                    print(f"            Erreur persistante après {max_retries} tentatives")
                raise

    raise Exception("Max retries atteint sans succès")


# ============================================================
# SYSTEM PROMPT (fallback si le fichier prompt n'existe pas)
# ============================================================
PROMPT_FILE = os.path.join("prompt_expert_btp.md")

SYSTEM_PROMPT = """Tu es un expert senior en bois d'ingenierie BTP. Tu analyses des dossiers d'appels d'offres (CCTP, DPGF, plans) pour determiner si une affaire est interessante pour un fournisseur de BLC, CLT, poutres en I et LVL.

Reponds UNIQUEMENT en JSON :
{"verdict": "Non interessant" ou "A reverifier" ou "Interessant", "confiance": "Haute" ou "Moyenne" ou "Faible", "commentaire": "texte brut une seule ligne max 200 mots"}
"""

# Variable pour le prompt dynamique (remplie par update_prompt.py)
DYNAMIC_PROMPT = ""


# ============================================================
# FILTRAGE DU BRUIT
# ============================================================
def filtrer_resume(resume_text: str) -> str:
    """Filtre le resume pour ne garder que les paragraphes pertinents."""

    keywords_keep = [
        "lamellé", "blc", "clt", "lvl", "lamibois", "poutre en i",
        "gl24", "gl28", "gl32", "gl36",
        "charpente", "bois massif", "ossature bois", "bardage bois",
        "fermette", "pannes", "chevron", "arbalétrier", "poteau",
        "solive", "plancher bois", "mur bois", "toiture bois",
        "m³", "m3", "volume", "cubage",
        "bois de france", "bois français", "bois local", "bois régional",
        "circuit court", "filière locale", "bois des alpes",
        "scolité", "scolyté", "pin maritime", "douglas",
        "essence", "provenance", "origine",
        "pefc", "fsc",
        "lot ", "structure bois", "gros œuvre",
        "dpgf", "prix global", "forfaitaire", "désignation",
        "quantité", "unité", "p.u.", "total",
    ]

    keywords_remove = [
        "l'entrepreneur est tenu", "l'entreprise devra",
        "obligation de résultat", "obligation de moyens",
        "assurance décennale", "assurance responsabilité",
        "coordonnées des intervenants", "maîtrise d'ouvrage",
        "contrôle technique", "coordination sps",
        "norme nf en", "norme en ", "norme iso",
        "dtu ", "règles professionnelles",
        "conditions générales", "clauses administratives",
        "pénalités de retard", "délai d'exécution",
        "réception des travaux", "garantie de parfait",
        "sécurité incendie", "accessibilité pmr",
        "gestion des déchets", "tri des déchets",
        "plan d'installation de chantier",
        "compte prorata", "compte interentreprises",
    ]

    lines = resume_text.split("\n")
    filtered_lines = []
    filtered_lines.extend(lines[:20])

    in_dpgf = False

    for line in lines[20:]:
        line_lower = line.lower().strip()

        if not line_lower:
            filtered_lines.append(line)
            continue

        if "données quantitatives" in line_lower or "dpgf" in line_lower or "feuille :" in line_lower:
            in_dpgf = True

        if in_dpgf:
            filtered_lines.append(line)
            continue

        if any(kw in line_lower for kw in keywords_remove):
            continue

        if any(kw in line_lower for kw in keywords_keep):
            filtered_lines.append(line)
        elif len(line_lower) < 80:
            filtered_lines.append(line)

    filtered_text = "\n".join(filtered_lines)
    reduction = (1 - len(filtered_text) / len(resume_text)) * 100 if resume_text else 0
    print(f"      Filtrage : {len(resume_text):,} -> {len(filtered_text):,} caracteres (-{reduction:.0f}%)")

    return filtered_text


# ============================================================
# PRE-ANALYSE PYTHON
# ============================================================
def extract_key_mentions(resume_text: str) -> str:
    """Pre-scan Python : extrait les lignes critiques et les met en tete."""

    keywords_origine = [
        "bois de france", "bois français", "bois local", "bois régional",
        "circuit court", "filière locale", "filière courte",
        "origine france", "provenance france", "provenance locale",
        "bois certifié france", "forêts françaises", "bois hexagonal",
        "bois des alpes", "scolité", "scolyté",
        "pin maritime", "pin des landes",
        "douglas français", "douglas du",
        "bois du jura", "bois des vosges", "bois du massif central",
        "bois de chartreuse", "bois de savoie",
        "bois normand", "bois breton", "bois landais",
        "pefc france", "bois qualité savoie",
        "bois des territoires",
        "marque bois des alpes", "bois local certifié",
        "impérativement des bois", "obligatoirement issu",
        "devront provenir de", "essence locale",
        "approvisionnement local", "ressource locale",
    ]

    keywords_produits = [
        "lamellé", "blc", "clt", "poutre en i", "lvl", "lamibois",
        "lamellé-collé", "lamellé collé", "lamellé croisé",
        "bois lamellé", "gl24", "gl28", "gl32",
    ]

    alertes = []
    produits = []
    volumes = []

    for line in resume_text.split("\n"):
        line_lower = line.lower().strip()
        if not line_lower or len(line_lower) < 5:
            continue

        for kw in keywords_origine:
            if kw in line_lower:
                alertes.append(line.strip())
                break

        for kw in keywords_produits:
            if kw in line_lower and len(line.strip()) > 10:
                produits.append(line.strip())
                break

        if re.search(r'\d+[.,]?\d*\s*m[32]\b|\d+[.,]?\d*\s*ml\b', line_lower):
            context_keywords = [
                "lamellé", "blc", "clt", "lvl", "poutre", "charpente",
                "panneau", "panne", "arbalétrier", "chevron", "poteau",
                "plancher", "mur", "toiture", "structure", "bois",
                "ferme", "arc", "portique", "solive", "traverse",
                "m3", "m2",
            ]
            if any(ck in line_lower for ck in context_keywords):
                lines_list = resume_text.split("\n")
                try:
                    idx = lines_list.index(line)
                    context_before = " | ".join(
                        l.strip() for l in lines_list[max(0, idx - 3):idx]
                        if l.strip()
                    )
                    if context_before:
                        volumes.append(f"[contexte: {context_before}] {line.strip()}")
                    else:
                        volumes.append(line.strip())
                except ValueError:
                    volumes.append(line.strip())

    alertes = list(dict.fromkeys(alertes))
    produits = list(dict.fromkeys(produits))
    volumes = list(dict.fromkeys(volumes))

    header = "=== PRE-ANALYSE AUTOMATIQUE (lire en priorite) ===\n"

    if alertes:
        header += "\n*** ALERTES ORIGINE BOIS — VERIFIER IMMEDIATEMENT ***\n"
        for a in alertes[:15]:
            header += f"  -> {a[:200]}\n"
        header += "Si une contrainte bois local/regional est confirmee -> verdict 'Non interessant' immediat.\n"
    else:
        header += "\nOK — AUCUNE ALERTE BOIS LOCAL detectee dans le texte.\n"

    if produits:
        header += f"\nPRODUITS CIBLES MENTIONNES ({len(produits)} occurrences) :\n"
        for p in produits[:25]:
            header += f"  -> {p[:200]}\n"
    else:
        header += "\nAUCUN PRODUIT CIBLE (BLC/CLT/LVL/poutre en I) detecte.\n"

    if volumes:
        header += f"\nLIGNES AVEC VOLUMES/QUANTITES ({len(volumes)} trouvees) :\n"
        for v in volumes[:25]:
            header += f"  -> {v[:200]}\n"
    else:
        header += "\nAUCUN VOLUME EN M3 TROUVE — volumes probablement en ML, m2, ou non definis.\n"

    header += "\n=== FIN PRE-ANALYSE ===\n\n"

    return header


# ============================================================
# PHASE 2 : ANALYSE DES PLANS (extraction texte)
# ============================================================
def analyze_plans_phase2(code: str, download_dir: str, first_result: dict,
                         system_prompt: str, client) -> dict:
    """Phase 2 : analyse des plans techniques par extraction texte.

    Appelée uniquement si Phase 1 retourne "À revérifier".
    Utilise document_analyzer.extract_plans() pour extraire le texte
    structuré des plans, puis envoie à Mistral pour juger l'envergure.
    """
    from modules.document_analyzer import extract_plans

    plans_data = extract_plans(code, download_dir)

    # Rien à analyser
    if not plans_data["has_products"] and not plans_data["scanned_pages"]:
        print(f"      Aucun produit cible dans les plans")
        first_result["commentaire"] += " Plans analysés : aucun produit cible détecté."
        return first_result

    # Pause pour respecter la fenêtre glissante après Phase 1
    print(f"      Pause 75s avant synthese plans...")
    time.sleep(75)

    print(f"      Synthese Mistral Phase 2...")

    phase2_prompt = (
        f"PHASE 2 — Tu dois trancher sur une affaire classée 'À revérifier' en Phase 1.\n\n"
        f"=== RÉSULTAT PHASE 1 (CCTP/DPGF) ===\n"
        f"Verdict : {first_result['verdict']}\n"
        f"Commentaire : {first_result['commentaire']}\n\n"
        f"=== DONNÉES EXTRAITES DES PLANS ===\n"
        f"{plans_data['structured_text']}\n\n"
        f"=== RÈGLES DE DÉCISION PHASE 2 ===\n\n"
        f"Tu ne peux PAS calculer un volume exact depuis les plans. "
        f"Tu dois juger l'ENVERGURE de l'affaire à partir des indicateurs.\n\n"
        f"INDICATEURS → INTÉRESSANT (affaire d'envergure significative) :\n"
        f"- Nombreuses mentions de produits cibles (>10) réparties sur plusieurs plans\n"
        f"- Sections de grande taille (ex: 16x40, 20x50, 20x60 → poutres structurelles)\n"
        f"- Grande variété de sections (>3 types → structure complexe)\n"
        f"- Produits cibles en légende ET en annotations → usage systémique\n"
        f"- CLT en plancher/mur porteur → gros volumes probables\n"
        f"- Projet multi-bâtiments ou grande surface\n\n"
        f"INDICATEURS → NON INTÉRESSANT (affaire trop petite) :\n"
        f"- Peu de mentions (<5) concentrées sur un seul plan\n"
        f"- Petites sections uniquement (ex: 6x8, 8x10 → bois massif probable)\n"
        f"- Produit cible uniquement en légende, absent des annotations\n"
        f"- Projet de petite échelle (maison individuelle, extension)\n\n"
        f"INDICATEURS → À REVÉRIFIER (impossible de trancher) :\n"
        f"- Plans scannés ou illisibles\n"
        f"- Plans manifestement incomplets (produit mentionné en Phase 1 mais aucun plan correspondant)\n"
        f"- Produits confirmés mais ni sections ni quantités visibles\n"
        f"- Mélange ambigu entre bois massif et lamellé-collé\n\n"
        f"IMPORTANT :\n"
        f"- N'invente PAS de volume. Ne calcule PAS de m³.\n"
        f"- Juge l'envergure globale, pas les détails.\n"
        f"- Si les plans sont incomplets ou scannés, dis-le et reste en 'À revérifier'.\n"
        f"- 'LC' suivi d'une section (ex: LC 16x40HT) = Lamellé Collé confirmé.\n\n"
        f"Reponds en JSON : "
        f'{{"verdict": "...", "confiance": "...", "commentaire": "..."}}'
    )

    try:
        response = mistral_api_call_with_retry(
            client=client,
            model="mistral-medium-2508",
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": phase2_prompt},
            ],
            temperature=0.1,
            max_tokens=1000,
        )

        # Logger les tokens
        if hasattr(response, 'usage') and response.usage:
            TOKEN_STATS["phase_2_plans"] = log_token_usage(
                "Phase 2 - Synthèse plans",
                response.usage.__dict__ if hasattr(response.usage, '__dict__') else response.usage,
                time.time()
            )

        raw_p2 = response.choices[0].message.content.strip()
        time.sleep(12)

        clean_p2 = raw_p2.replace("```json", "").replace("```", "").strip()
        result_p2 = json.loads(clean_p2)

        verdict_p2 = result_p2.get("verdict", first_result["verdict"])
        confiance_p2 = result_p2.get("confiance", "Faible")
        commentaire_p2 = result_p2.get("commentaire", first_result["commentaire"])

        if verdict_p2 in ["Non intéressant", "À revérifier", "Intéressant"]:
            print(f"      Verdict Phase 2 : {verdict_p2} (etait {first_result['verdict']})")
            return {
                "verdict": verdict_p2,
                "confiance": confiance_p2,
                "commentaire": commentaire_p2 + " [analyse plans incluse]",
            }
        else:
            print(f"      Verdict Phase 2 invalide ({verdict_p2}), conserve Phase 1")
            first_result["commentaire"] += " [plans analysés, verdict Phase 2 invalide]"
            return first_result

    except json.JSONDecodeError:
        print(f"      Phase 2 : réponse non-JSON : {raw_p2[:200]}")
        first_result["commentaire"] += " [plans analysés, erreur parsing Phase 2]"
        return first_result

    except Exception as e:
        print(f"      Erreur Phase 2 : {e}")
        first_result["commentaire"] += f" [erreur Phase 2: {str(e)[:80]}]"
        return first_result


# ============================================================
# ANALYSE PRINCIPALE (PHASE 1 + PHASE 2)
# ============================================================
def analyze_with_mistral(code: str, download_dir: str) -> dict:
    """Analyse un chantier via Mistral Medium 3.

    Phase 1 : Analyse du résumé CCTP/DPGF.
    Phase 2 : Si "À revérifier", analyse des plans par extraction texte.
    """
    api_key = os.getenv("MISTRAL_API_KEY")

    if not api_key:
        print("      MISTRAL_API_KEY non definie dans .env — analyse IA ignoree")
        return {"verdict": "Erreur", "confiance": "Faible", "commentaire": "Cle API Mistral manquante"}

    # Lire le resume (CCTP/DPGF uniquement, généré par document_analyzer)
    resume_path = os.path.join(download_dir, code, f"_resume_{code}.txt")

    if not os.path.exists(resume_path):
        return {"verdict": "Erreur", "confiance": "Faible", "commentaire": "Resume introuvable"}

    with open(resume_path, "r", encoding="utf-8") as f:
        resume_text = f.read()

    # Filtrer le bruit
    resume_text = filtrer_resume(resume_text)

    # Tronquer si trop long (Mistral Medium 3 : 131K tokens max)
    if len(resume_text) > 250000:
        resume_text = resume_text[:125000] + "\n\n[... tronque ...]\n\n" + resume_text[-125000:]

    # Pre-analyse Python
    key_mentions = extract_key_mentions(resume_text)
    enriched_text = key_mentions + resume_text

    nb_alertes = key_mentions.count("->")
    print(f"      Pre-analyse : {nb_alertes} lignes cles extraites")
    print(f"      Analyse IA en cours ({len(resume_text):,} caracteres)...")

    # Contexte produits entreprise
    products_context = ""
    products_file = os.path.join("feedback", "produits_entreprise.txt")
    if os.path.exists(products_file):
        with open(products_file, "r", encoding="utf-8") as f:
            products_context = f"\nCONTEXTE ENTREPRISE :\n{f.read()}\n"

    # Charger le prompt depuis fichier si disponible
    if os.path.exists(PROMPT_FILE):
        with open(PROMPT_FILE, "r", encoding="utf-8") as f:
            system_prompt = f.read()
    else:
        system_prompt = SYSTEM_PROMPT

    # Ajouter le prompt dynamique si present
    if DYNAMIC_PROMPT:
        system_prompt += f"\n{DYNAMIC_PROMPT}\n"

    # Initialiser le tracking des tokens
    TOKEN_STATS["start_time"] = time.time()

    try:
        client = Mistral(api_key=api_key)

        # ── PHASE 1 : Analyse CCTP/DPGF ──
        response = mistral_api_call_with_retry(
            client=client,
            model="mistral-medium-2508",
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": f"Analyse ce chantier :{products_context}\n\n{enriched_text}"},
            ],
            temperature=0.1,
            max_tokens=1000,
        )

        if hasattr(response, 'usage') and response.usage:
            TOKEN_STATS["phase_1_texte"] = log_token_usage(
                "Phase 1 - Analyse texte",
                response.usage.__dict__ if hasattr(response.usage, '__dict__') else response.usage,
                time.time()
            )

        raw_response = response.choices[0].message.content.strip()
        time.sleep(12)

        # Parser le JSON
        clean = raw_response.replace("```json", "").replace("```", "").strip()
        result = json.loads(clean)

        verdict = result.get("verdict", "Erreur")
        confiance = result.get("confiance", "Faible")
        commentaire = result.get("commentaire", "Pas de commentaire")

        if verdict not in ["Non intéressant", "À revérifier", "Intéressant"]:
            verdict = "À revérifier"
            commentaire = f"[Verdict inattendu: {result.get('verdict')}] {commentaire}"

        if confiance not in ["Haute", "Moyenne", "Faible"]:
            confiance = "Moyenne"

        print(f"      Verdict Phase 1 : {verdict} (confiance {confiance})")
        print(f"      Commentaire : {commentaire[:80]}...")

        final_result = {
            "verdict": verdict,
            "confiance": confiance,
            "commentaire": commentaire,
        }

        # ── PHASE 2 : Analyse des plans (si "À revérifier") ──
        if verdict == "À revérifier":
            print(f"      Verdict 'A reverifier' -> analyse des plans...")
            final_result = analyze_plans_phase2(
                code, download_dir, final_result, system_prompt, client
            )

        # Rapport de tokens
        print_token_report()

        return final_result

    except json.JSONDecodeError:
        print(f"      Reponse Mistral non-JSON : {raw_response[:200]}")
        return {
            "verdict": "À revérifier",
            "confiance": "Faible",
            "commentaire": f"Erreur parsing reponse IA : {raw_response[:150]}",
        }

    except Exception as e:
        print(f"      Erreur API Mistral : {e}")
        return {
            "verdict": "Erreur",
            "confiance": "Faible",
            "commentaire": f"Erreur API : {str(e)[:100]}",
        }


def save_verdict(code: str, download_dir: str, result: dict):
    """Sauvegarde le verdict dans un fichier texte à côté du résumé."""
    verdict_path = os.path.join(download_dir, code, f"_verdict_{code}.txt")
    with open(verdict_path, "w", encoding="utf-8") as f:
        f.write(f"VERDICT: {result['verdict']}\n")
        f.write(f"CONFIANCE: {result['confiance']}\n")
        f.write(f"COMMENTAIRE: {result['commentaire']}\n")
    print(f"      Verdict sauvegarde : _verdict_{code}.txt")