"""
scraper.py — Récupère les deals depuis :
  • Dealabs.com  (RSS + scraping)      → agrège 20+ sites FR
  • Amazon.fr    (bestsellers / promo)
  • Cdiscount    (bons plans RSS)
  • Veepee        (ventes flash)
  • Rakuten       (cashback + promos)
"""
import hashlib
import logging
import re
import time
import feedparser
import requests
from bs4 import BeautifulSoup
from datetime import datetime
from typing import List, Dict, Optional
from config import config

logger = logging.getLogger(__name__)

HEADERS = {
    "User-Agent": config.USER_AGENT,
    "Accept-Language": "fr-FR,fr;q=0.9",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

# ─── MARCHANDS RECONNUS ───────────────────────────────────────────────────────
MERCHANT_LOGOS = {
    "amazon":     "🟠", "cdiscount": "🔴", "fnac": "⚫",
    "darty":      "🔵", "boulanger": "🟣", "leroy merlin": "🟢",
    "decathlon":  "🔵", "la redoute": "🟤", "zalando": "🟠",
    "veepee":     "🔴", "vente-privee": "🔴", "rue du commerce": "⚪",
    "electro depot":"🟡","ldlc": "🟠", "rakuten": "🔴",
    "back market": "🟢", "cultura": "🟡", "maisons du monde": "🟤",
    "micromania": "🟣", "leclerc": "🔵",
}


def make_deal_id(url: str) -> str:
    return hashlib.md5(url.encode()).hexdigest()[:16]


def detect_merchant(text: str) -> str:
    text_lower = text.lower()
    for merchant in MERCHANT_LOGOS:
        if merchant in text_lower:
            return merchant.title()
    return "Autre"


def detect_category(text: str) -> str:
    text_lower = text.lower()
    mapping = {
        "tech": ["téléphone", "smartphone", "laptop", "ordinateur", "écran", "tv",
                 "casque", "écouteur", "tablette", "cpu", "gpu", "ram", "ssd",
                 "imprimante", "clavier", "souris", "iphone", "samsung", "apple"],
        "jeux": ["ps5", "ps4", "xbox", "nintendo", "switch", "jeu vidéo",
                 "playstation", "steam", "gaming", "manette"],
        "maison": ["aspirateur", "cafetière", "robot", "frigo", "lave-linge",
                   "meuble", "literie", "canapé", "cuisine", "jardin", "tondeuse"],
        "mode": ["chaussure", "vêtement", "t-shirt", "jean", "veste", "manteau",
                 "sac", "sneaker", "basket", "adidas", "nike", "puma"],
        "sport": ["vélo", "trottinette", "fitness", "sport", "musculation",
                  "football", "tennis", "raquette", "piscine", "surf"],
        "beaute": ["parfum", "crème", "sérum", "maquillage", "cosmétique",
                   "shampooing", "soin", "beauté"],
        "auto": ["voiture", "pneu", "auto", "moto", "gps", "dashcam", "accessoire auto"],
        "alimentaire": ["café", "chocolat", "vin", "bière", "nourriture", "alimentation",
                        "nutri", "complément", "protéine"],
        "voyage": ["hôtel", "vol", "voyage", "séjour", "airbnb", "location", "croisière"],
    }
    for cat, keywords in mapping.items():
        if any(kw in text_lower for kw in keywords):
            return cat
    return "tous"


# ─── SOURCE 1 : DEALABS RSS ───────────────────────────────────────────────────

DEALABS_RSS_FEEDS = [
    ("https://www.dealabs.com/rss/hotdeals", "tous"),
    ("https://www.dealabs.com/groupe/high-tech/rss", "tech"),
    ("https://www.dealabs.com/groupe/jeux-video/rss", "jeux"),
    ("https://www.dealabs.com/groupe/maison-et-jardin/rss", "maison"),
    ("https://www.dealabs.com/groupe/mode/rss", "mode"),
    ("https://www.dealabs.com/groupe/sport-plein-air/rss", "sport"),
    ("https://www.dealabs.com/groupe/beaute-sante/rss", "beaute"),
]


def parse_dealabs_temperature(entry) -> int:
    """Extrait la température (score) depuis l'entrée RSS Dealabs."""
    try:
        # Cherche dans le summary ou le titre
        text = entry.get("summary", "") + entry.get("title", "")
        match = re.search(r"(\d+)°", text)
        if match:
            return int(match.group(1))
        # Tag dealabs:temperature
        for tag in entry.get("tags", []):
            if "temperature" in tag.get("term", "").lower():
                return int(re.search(r"\d+", tag["term"]).group())
    except Exception:
        pass
    return 0


def parse_price_from_text(text: str):
    """Extrait prix actuel et prix original depuis un texte."""
    prices = re.findall(r"(\d+[,.]?\d*)\s*€", text)
    if len(prices) >= 2:
        try:
            price = float(prices[0].replace(",", "."))
            original = float(prices[1].replace(",", "."))
            if original > price:
                return price, original
        except ValueError:
            pass
    elif len(prices) == 1:
        try:
            return float(prices[0].replace(",", ".")), None
        except ValueError:
            pass
    return None, None


def scrape_dealabs_rss() -> List[Dict]:
    deals = []
    for feed_url, default_cat in DEALABS_RSS_FEEDS:
        try:
            feed = feedparser.parse(feed_url)
            for entry in feed.entries[:30]:
                title = entry.get("title", "")
                url = entry.get("link", "")
                summary = entry.get("summary", "")
                if not url or not title:
                    continue

                soup = BeautifulSoup(summary, "html.parser")
                full_text = soup.get_text(" ")

                price, original_price = parse_price_from_text(full_text)
                temperature = parse_dealabs_temperature(entry)

                # Calcul discount
                discount_pct = 0
                if price and original_price and original_price > 0:
                    discount_pct = int((1 - price / original_price) * 100)

                # Image
                img_tag = soup.find("img")
                image_url = img_tag["src"] if img_tag and img_tag.get("src") else None

                merchant = detect_merchant(title + " " + full_text)
                category = detect_category(title + " " + full_text) or default_cat

                deals.append({
                    "deal_id": make_deal_id(url),
                    "title": title[:200],
                    "description": full_text[:500],
                    "price": price,
                    "original_price": original_price,
                    "discount_pct": discount_pct,
                    "temperature": temperature,
                    "url": url,
                    "image_url": image_url,
                    "merchant": merchant,
                    "category": category,
                    "source": "dealabs",
                })
            time.sleep(1)
        except Exception as e:
            logger.warning(f"Erreur RSS Dealabs ({feed_url}): {e}")

    logger.info(f"Dealabs RSS → {len(deals)} deals trouvés")
    return deals


# ─── SOURCE 2 : AMAZON.FR BESTSELLERS PROMOS ─────────────────────────────────

AMAZON_PROMO_URLS = [
    ("https://www.amazon.fr/gp/goldbox", "tous"),
    ("https://www.amazon.fr/deals", "tous"),
]


def scrape_amazon_deals() -> List[Dict]:
    deals = []
    for url, cat in AMAZON_PROMO_URLS:
        try:
            resp = requests.get(url, headers=HEADERS, timeout=config.REQUEST_TIMEOUT)
            soup = BeautifulSoup(resp.text, "html.parser")

            # Cartes deals Amazon
            for card in soup.select("[data-testid='deal-card'], .a-cardui")[:20]:
                try:
                    title_el = card.select_one("span.a-text-normal, .dealTitle")
                    price_el = card.select_one("span.a-price-whole")
                    badge_el = card.select_one("span.badgeLabel, .savingsPercentage")
                    link_el = card.select_one("a[href]")

                    if not title_el or not link_el:
                        continue

                    title = title_el.get_text(strip=True)
                    href = link_el["href"]
                    full_url = f"https://www.amazon.fr{href}" if href.startswith("/") else href
                    price_text = price_el.get_text(strip=True) if price_el else "0"
                    discount_text = badge_el.get_text(strip=True) if badge_el else "0"

                    price = float(re.sub(r"[^\d,]", "", price_text).replace(",", ".") or 0)
                    discount_pct = int(re.sub(r"[^\d]", "", discount_text) or 0)

                    img_el = card.select_one("img")
                    image_url = img_el["src"] if img_el else None

                    if title and discount_pct > 0:
                        deals.append({
                            "deal_id": make_deal_id(full_url),
                            "title": title[:200],
                            "price": price or None,
                            "discount_pct": discount_pct,
                            "temperature": discount_pct * 2,  # estimé
                            "url": full_url,
                            "image_url": image_url,
                            "merchant": "Amazon",
                            "category": detect_category(title),
                            "source": "amazon",
                        })
                except Exception:
                    continue
            time.sleep(2)
        except Exception as e:
            logger.warning(f"Erreur scraping Amazon: {e}")

    logger.info(f"Amazon → {len(deals)} deals trouvés")
    return deals


# ─── SOURCE 3 : CDISCOUNT RSS ────────────────────────────────────────────────

def scrape_cdiscount_rss() -> List[Dict]:
    deals = []
    try:
        feed = feedparser.parse("https://www.cdiscount.com/rss/bonsplans.xml")
        for entry in feed.entries[:25]:
            title = entry.get("title", "")
            url = entry.get("link", "")
            summary = entry.get("summary", "")
            if not url:
                continue

            soup = BeautifulSoup(summary, "html.parser")
            full_text = soup.get_text(" ")
            price, original_price = parse_price_from_text(full_text)

            discount_pct = 0
            if price and original_price:
                discount_pct = int((1 - price / original_price) * 100)

            img_el = soup.find("img")
            image_url = img_el["src"] if img_el else None

            deals.append({
                "deal_id": make_deal_id(url),
                "title": title[:200],
                "description": full_text[:500],
                "price": price,
                "original_price": original_price,
                "discount_pct": discount_pct,
                "temperature": discount_pct * 1.5,
                "url": url,
                "image_url": image_url,
                "merchant": "Cdiscount",
                "category": detect_category(title),
                "source": "cdiscount",
            })
        time.sleep(1)
    except Exception as e:
        logger.warning(f"Erreur Cdiscount RSS: {e}")

    logger.info(f"Cdiscount → {len(deals)} deals trouvés")
    return deals


# ─── SOURCE 4 : VEEPEE (VENTE-PRIVÉE) ────────────────────────────────────────

def scrape_veepee() -> List[Dict]:
    """Récupère les ventes flash actives sur Veepee."""
    deals = []
    try:
        url = "https://www.veepee.fr/home/api/v1/sales/active"
        resp = requests.get(url, headers={**HEADERS, "Accept": "application/json"},
                            timeout=config.REQUEST_TIMEOUT)
        if resp.status_code != 200:
            return deals
        data = resp.json()
        for sale in (data.get("sales") or data.get("data") or [])[:15]:
            title = sale.get("brandLabel") or sale.get("name", "")
            url_sale = f"https://www.veepee.fr/home/{sale.get('id', '')}"
            discount_pct = sale.get("discountRate", 0)
            image_url = sale.get("image", {}).get("url") if isinstance(sale.get("image"), dict) else None

            if title and discount_pct:
                deals.append({
                    "deal_id": make_deal_id(url_sale),
                    "title": f"Vente flash {title} — -{discount_pct}%",
                    "discount_pct": discount_pct,
                    "temperature": discount_pct * 3,
                    "url": url_sale,
                    "image_url": image_url,
                    "merchant": "Veepee",
                    "category": detect_category(title),
                    "source": "veepee",
                })
    except Exception as e:
        logger.warning(f"Erreur Veepee: {e}")

    logger.info(f"Veepee → {len(deals)} deals trouvés")
    return deals


# ─── AGRÉGATEUR PRINCIPAL ─────────────────────────────────────────────────────

def fetch_all_deals() -> List[Dict]:
    """Lance tous les scrapers et retourne la liste combinée."""
    all_deals = []
    scrapers = [
        ("Dealabs RSS", scrape_dealabs_rss),
        ("Amazon", scrape_amazon_deals),
        ("Cdiscount RSS", scrape_cdiscount_rss),
        ("Veepee", scrape_veepee),
    ]
    for name, scraper_fn in scrapers:
        try:
            deals = scraper_fn()
            all_deals.extend(deals)
            logger.info(f"✅ {name}: {len(deals)} deals")
        except Exception as e:
            logger.error(f"❌ {name} a planté: {e}")

    # Déduplique par deal_id
    seen = set()
    unique = []
    for d in all_deals:
        if d["deal_id"] not in seen:
            seen.add(d["deal_id"])
            unique.append(d)

    logger.info(f"🎯 Total unique: {len(unique)} deals")
    return unique


def deal_matches_user(deal: Dict, user: Dict) -> bool:
    """Vérifie si un deal correspond aux filtres d'un utilisateur."""
    plan = user.get("plan", "free")

    # Filtre par réduction minimum personnalisée
    min_discount = user.get("min_discount", config.FREE_MIN_DISCOUNT)
    if (deal.get("discount_pct") or 0) < min_discount:
        return False

    # Filtre température selon plan
    temp_limits = {
        "free": config.FREE_MIN_TEMPERATURE,
        "premium": config.PREMIUM_MIN_TEMPERATURE,
        "vip": config.VIP_MIN_TEMPERATURE,
    }
    if (deal.get("temperature") or 0) < temp_limits.get(plan, config.FREE_MIN_TEMPERATURE):
        return False

    # Filtre catégorie
    user_cats = (user.get("categories") or "tous").split(",")
    if "tous" not in user_cats and deal.get("category") not in user_cats:
        return False

    return True
