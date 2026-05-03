import os
from dataclasses import dataclass, field
from typing import List

@dataclass
class Config:
    # === TELEGRAM ===
    TELEGRAM_TOKEN: str = os.getenv("TELEGRAM_TOKEN", "TON_TOKEN_ICI")
    ADMIN_IDS: List[int] = field(default_factory=lambda: [
        int(x) for x in os.getenv("ADMIN_IDS", "0").split(",") if x
    ])

    # === STRIPE (paiements) ===
    STRIPE_SECRET_KEY: str = os.getenv("STRIPE_SECRET_KEY", "")
    STRIPE_WEBHOOK_SECRET: str = os.getenv("STRIPE_WEBHOOK_SECRET", "")
    STRIPE_PREMIUM_PRICE_ID: str = os.getenv("STRIPE_PREMIUM_PRICE_ID", "")
    STRIPE_VIP_PRICE_ID: str = os.getenv("STRIPE_VIP_PRICE_ID", "")

    # === BASE DE DONNÉES ===
    DB_PATH: str = "data/dealbot.db"

    # === SCRAPING ===
    CHECK_INTERVAL_SECONDS: int = 300       # Vérification toutes les 5 min
    REQUEST_TIMEOUT: int = 15
    USER_AGENT: str = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    )

    # === FILTRES PAR PLAN ===
    FREE_MIN_DISCOUNT: int = 50       # 50% de réduction minimum
    FREE_MIN_TEMPERATURE: int = 200   # Score Dealabs minimum
    FREE_ALERTS_PER_DAY: int = 5      # Alertes max/jour

    PREMIUM_MIN_DISCOUNT: int = 20    # 20% de réduction minimum
    PREMIUM_MIN_TEMPERATURE: int = 80 # Score Dealabs minimum
    PREMIUM_ALERTS_PER_DAY: int = 999 # Illimité

    VIP_MIN_DISCOUNT: int = 10        # 10% de réduction minimum
    VIP_MIN_TEMPERATURE: int = 30     # Score Dealabs minimum
    VIP_ALERTS_PER_DAY: int = 999

    # === PRIX ABONNEMENTS ===
    PREMIUM_PRICE_EUR: float = 4.99
    VIP_PRICE_EUR: float = 9.99

    # === CATÉGORIES DISPONIBLES ===
    CATEGORIES: dict = field(default_factory=lambda: {
        "tech": "💻 Tech & Électronique",
        "mode": "👗 Mode & Vêtements",
        "maison": "🏠 Maison & Jardin",
        "sport": "⚽ Sport",
        "jeux": "🎮 Jeux vidéo",
        "beaute": "💄 Beauté",
        "auto": "🚗 Auto",
        "alimentaire": "🛒 Alimentation",
        "voyage": "✈️ Voyage",
        "tous": "🌟 Toutes catégories",
    })

config = Config()
