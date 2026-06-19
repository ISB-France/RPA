

import os
import asyncio
from playwright.async_api import async_playwright, Page
from config import SITE_URL, SITE_USERNAME, SITE_PASSWORD, DOWNLOAD_DIR, FILE_FILTER


# ============================================================
# Temps d'attente (en millisecondes)
# ============================================================
WAIT_SHORT = 2000
WAIT_MEDIUM = 4000
WAIT_LONG = 6000


def should_download(filename: str) -> bool:
    """Vérifie si un fichier doit être téléchargé selon son nom et extension."""
    name_lower = filename.lower()
    ext = os.path.splitext(name_lower)[1]

    if ext not in [".pdf", ".xlsx", ".xls"]:
        return False

    # Mots prioritaires : si présents, on garde TOUJOURS
    priority_keywords = ["charpente", "structure bois", "bois lamell"]
    
    if any(kw in name_lower for kw in priority_keywords):
        return True

    # Sinon, exclude en premier
    for keyword in FILE_FILTER.get("exclude_keywords", []):
        if keyword.lower() in name_lower:
            print(f"      Ignore (exclu) : {filename}")
            return False

    # Puis include
    include_keywords = FILE_FILTER.get("include_keywords", [])
    if include_keywords:
        if any(kw.lower() in name_lower for kw in include_keywords):
            return True
        print(f"      Ignore (pas dans mots-cles) : {filename}")
        return False

    return True

async def create_browser():
    """Lance un navigateur visible (mode test)."""
    pw = await async_playwright().start()
    browser = await pw.chromium.launch(
        headless=True,
        slow_mo=0,
    )
    context = await browser.new_context(
        accept_downloads=True,
        viewport={"width": 1280, "height": 900},
    )
    page = await context.new_page()
    return pw, browser, context, page


async def login(page: Page, context):
    """Connexion au site."""
    print("🌐 Accès au site...")
    await page.goto(SITE_URL)
    await page.wait_for_load_state("networkidle")

    # Bouton "Connexion" (ouvre un nouvel onglet)
    print("   🔘 Clic sur 'Connexion'...")
    async with context.expect_page() as new_page_info:
        await page.get_by_role("link", name="Connexion").first.click()
    page = await new_page_info.value
    await page.wait_for_load_state("networkidle")
    await page.wait_for_timeout(WAIT_SHORT)

    # Utilisateur
    print("   📧 Saisie de l'utilisateur...")
    await page.locator("#username").fill(SITE_USERNAME)

    # Mot de passe
    print("   🔒 Saisie du mot de passe...")
    await page.locator("#password").fill(SITE_PASSWORD)

    # Bouton connexion
    print("   🔘 Clic 'Connexion' (formulaire)...")
    submit_btn = (
        page.get_by_role("button", name="Connexion")
        .or_(page.get_by_role("button", name="Se connecter"))
        .or_(page.locator("button[type='submit']"))
        .or_(page.locator("input[type='submit']"))
    )
    await submit_btn.first.click()
    await page.wait_for_load_state("networkidle")
    await page.wait_for_timeout(WAIT_MEDIUM)

    print("✅ Connecté.")
    return page


async def configure_search_list(page: Page):
    """Configure la liste CCTP (une seule fois après connexion)."""
    print("⚙️  Configuration de la liste de recherche...")

    # Les 3 points
    print("   🔘 Clic sur '...'...")
    await page.locator("#dropdownMenu2").first.click()
    await page.wait_for_timeout(WAIT_SHORT)

    # "Mes listes CCTP"
    print("   🔘 Sélection 'Mes listes CCTP'...")
    await page.locator("text=Mes listes CCTP").first.click()
    await page.wait_for_timeout(WAIT_SHORT)

    # Cocher "Liste Projets Attribués STRUCTURE"
    print("   ☑️  Cochage 'Liste Projets Attribués STRUCTURE'...")
    structure_row = page.locator("text=Liste Projets Attribués STRUCTURE").first
    await structure_row.click()
    await page.wait_for_timeout(WAIT_SHORT)

    # Valider
    print("   ✅ Clic 'Valider'...")
    valider_btn = (
        page.locator("text=Valider").first
        .or_(page.locator("button:has-text('Valider')").first)
        .or_(page.locator("input[value='Valider']").first)
        .or_(page.locator("button[type='submit']").first)
    )
    await valider_btn.click()
    await page.wait_for_timeout(WAIT_SHORT)

    # Fermer le pop-up
    print("   ✖️  Fermeture du pop-up...")
    close_btn = page.locator("button[data-dismiss='modal']").first
    await close_btn.evaluate("el => el.click()")
    await page.wait_for_timeout(WAIT_MEDIUM)

    print("✅ Liste configurée.")


async def search_code(page: Page, code: str) -> Page:
    """Recherche un code chantier et ouvre la page du chantier."""
    print(f"   🔍 Recherche du code : {code}")

    # Champ "Mots-clés"
    keywords_field = (
        page.locator("input[name*='mot']").first
        .or_(page.locator("input[name*='keyword']").first)
        .or_(page.locator("input[name*='search']").first)
        .or_(page.get_by_placeholder("Mots-clés").first)
        .or_(page.get_by_placeholder("Mots clés").first)
        .or_(page.get_by_label("Mots-clés").first)
    )
    await keywords_field.click()
    await page.keyboard.press("Control+a")
    await page.keyboard.press("Backspace")
    await keywords_field.fill(code)

    # Bouton "GO"
    print(f"   🔘 Clic 'GO'...")
    await page.get_by_role("button", name="GO").click()
    await page.wait_for_load_state("networkidle")
    await page.wait_for_timeout(30000)

    # Cliquer sur le chantier (ouvre une nouvelle fenêtre)
    print(f"   🔘 Clic sur le chantier...")
    chantier = page.locator("[class*='infoNomPrg'] u").first
    async with page.context.expect_page() as new_page_info:
        await chantier.click(timeout=10000)
    page = await new_page_info.value
    await page.wait_for_load_state("networkidle")
    await page.wait_for_timeout(WAIT_MEDIUM)
    print(f"   ✅ Page du chantier ouverte.")
    return page


async def navigate_to_files(page: Page):
    """Ouvre le modal Fichiers Mots Clés sur la page chantier."""
    print(f"   📂 Navigation vers les fichiers...")

    # Afficher le menu Documents techniques via JavaScript
    print(f"   🔘 Affichage du menu Documents techniques...")
    await page.evaluate("afficheactiondce()")
    await page.wait_for_timeout(WAIT_SHORT)

    # Cliquer "Fichiers Mots Clés" (ouvre un modal, pas un nouvel onglet)
    print(f"   🔘 Clic 'Fichiers Mots Clés'...")
    await page.locator("a[title='Fichiers Mots Clés']").click()
    await page.wait_for_timeout(WAIT_MEDIUM)

    print(f"   ✅ Page des fichiers atteinte.")
    return page


async def download_files(page: Page, code: str) -> list[str]:
    """Télécharge les fichiers pertinents de la page."""
    downloaded_files = []
    code_dir = os.path.join(DOWNLOAD_DIR, code)
    os.makedirs(code_dir, exist_ok=True)

    all_links = await page.locator("a[href]").all()
    print(f"      {len(all_links)} liens trouves sur la page")

    # PHASE 1 : SCANNER tous les noms de fichiers
    file_links = []
    for link in all_links:
        try:
            href = await link.get_attribute("href") or ""
            link_text = (await link.inner_text()).strip()
            filename_hint = href.split("/")[-1].split("?")[0] if "/" in href else link_text
            href_lower = href.lower()
            text_lower = link_text.lower()

            is_target = (
                href_lower.endswith(".pdf") or
                href_lower.endswith(".xlsx") or
                href_lower.endswith(".xls") or
                text_lower.endswith(".pdf") or
                text_lower.endswith(".xlsx") or
                text_lower.endswith(".xls")
            )

            if is_target:
                file_links.append({
                    "link": link,
                    "href": href,
                    "text": link_text,
                    "hint": filename_hint,
                    "name_lower": (link_text + " " + filename_hint).lower(),
                })
        except:
            continue

    print(f"      {len(file_links)} fichier(s) detecte(s)")

    # PHASE 2 : DÉCIDER quoi télécharger
    has_cctp_charpente = any(
        "cctp" in f["name_lower"] and (
            "charpente" in f["name_lower"] or
            "structure bois" in f["name_lower"] or
            "bois lamell" in f["name_lower"]
        )
        for f in file_links
    )

    to_download = []
    for f in file_links:
        name = f["name_lower"]

        if not should_download(f["hint"]) and not should_download(f["text"]):
            continue

        if has_cctp_charpente and "cctp" in name:
            if not ("charpente" in name or "structure" in name or "bois" in name or "gros" in name):
                print(f"      Skip CCTP non pertinent : {f['text']}")
                continue

        to_download.append(f)

    print(f"      {len(to_download)} fichier(s) a telecharger")

    # PHASE 3 : TÉLÉCHARGER
    download_count = 0
    for f in to_download:
        link = f["link"]
        href = f["href"]
        link_text = f["text"]
        filename_hint = f["hint"]

        print(f"      Telechargement : {link_text or filename_hint}...")
        try:
            pages_before = len(page.context.pages)

            async with page.expect_download(timeout=30000) as download_info:
                await link.click()
            download = await download_info.value
            filepath = os.path.join(code_dir, download.suggested_filename)
            await download.save_as(filepath)
            downloaded_files.append(filepath)
            download_count += 1
            print(f"      OK : {download.suggested_filename}")

            await asyncio.sleep(0.5)
            pages_after = page.context.pages
            if len(pages_after) > pages_before:
                for extra_page in pages_after[pages_before:]:
                    try:
                        await extra_page.close()
                        await asyncio.sleep(0.3)
                    except:
                        pass

        except:
            try:
                response = await page.context.request.get(href)
                if response.ok:
                    clean_name = filename_hint if "." in filename_hint else f"{link_text}.pdf"
                    clean_name = clean_name.replace("/", "_").replace("\\", "_")
                    filepath = os.path.join(code_dir, clean_name)
                    with open(filepath, "wb") as f_out:
                        f_out.write(await response.body())
                    downloaded_files.append(filepath)
                    download_count += 1
                    print(f"      OK (alt) : {clean_name}")
            except Exception as e2:
                print(f"      Echec : {e2}")

    print(f"      {download_count} fichier(s) telecharge(s) pour {code}")
    return downloaded_files


async def close_browser(pw, browser):
    """Ferme le navigateur proprement."""
    await browser.close()
    await pw.stop()
    