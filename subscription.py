"""
subscription.py — Gestion des abonnements via Stripe
"""
import logging
import stripe
from datetime import datetime, timedelta
from config import config
from database import update_user, get_or_create_user

logger = logging.getLogger(__name__)

stripe.api_key = config.STRIPE_SECRET_KEY

PLANS = {
    "premium": {
        "name": "🥈 Premium",
        "price": config.PREMIUM_PRICE_EUR,
        "price_id": config.STRIPE_PREMIUM_PRICE_ID,
        "description": "Alertes illimitées · Réductions dès 20% · Catégories au choix",
        "duration_days": 30,
    },
    "vip": {
        "name": "👑 VIP",
        "price": config.VIP_PRICE_EUR,
        "price_id": config.STRIPE_VIP_PRICE_ID,
        "description": "Alertes illimitées · Réductions dès 10% · Accès prioritaire · Support direct",
        "duration_days": 30,
    },
}


def create_checkout_session(telegram_id: int, plan: str, success_url: str, cancel_url: str) -> Optional[str]:
    """Crée une session Stripe Checkout et retourne l'URL de paiement."""
    try:
        plan_info = PLANS.get(plan)
        if not plan_info or not plan_info["price_id"]:
            logger.error(f"Plan inconnu ou price_id manquant: {plan}")
            return None

        session = stripe.checkout.Session.create(
            payment_method_types=["card"],
            line_items=[{"price": plan_info["price_id"], "quantity": 1}],
            mode="subscription",
            success_url=success_url + f"?telegram_id={telegram_id}&plan={plan}",
            cancel_url=cancel_url,
            metadata={"telegram_id": str(telegram_id), "plan": plan},
            client_reference_id=str(telegram_id),
        )
        return session.url
    except stripe.error.StripeError as e:
        logger.error(f"Erreur Stripe checkout: {e}")
        return None


def activate_subscription(telegram_id: int, plan: str):
    """Active l'abonnement d'un utilisateur après paiement confirmé."""
    expires = (datetime.now() + timedelta(days=30)).isoformat()
    update_user(telegram_id, plan=plan, plan_expires=expires)
    logger.info(f"✅ Abonnement {plan} activé pour {telegram_id} jusqu'au {expires}")


def handle_stripe_webhook(payload: bytes, sig_header: str) -> dict:
    """Traite les webhooks Stripe (paiements confirmés, annulations...)."""
    try:
        event = stripe.Webhook.construct_event(
            payload, sig_header, config.STRIPE_WEBHOOK_SECRET
        )
    except (ValueError, stripe.error.SignatureVerificationError) as e:
        logger.error(f"Webhook Stripe invalide: {e}")
        return {"error": str(e)}

    if event["type"] == "checkout.session.completed":
        session = event["data"]["object"]
        telegram_id = int(session["metadata"].get("telegram_id", 0))
        plan = session["metadata"].get("plan", "premium")
        if telegram_id:
            activate_subscription(telegram_id, plan)
            return {"activated": telegram_id, "plan": plan}

    elif event["type"] in ("customer.subscription.deleted", "customer.subscription.paused"):
        subscription = event["data"]["object"]
        customer_id = subscription["customer"]
        # Retrouver le user via stripe_customer_id
        logger.info(f"Abonnement annulé pour customer {customer_id}")

    return {"received": True}


def get_plan_keyboard():
    """Retourne les données pour afficher les plans dans Telegram."""
    return PLANS


def format_plan_message() -> str:
    lines = ["💎 *Choisissez votre abonnement :*\n"]
    for plan_key, info in PLANS.items():
        lines.append(
            f"{info['name']} — *{info['price']}€/mois*\n"
            f"_{info['description']}_\n"
        )
    lines.append("\n📌 *Plan Gratuit* (actuel) : 5 alertes/jour · Réductions ≥ 50%")
    return "\n".join(lines)


# Import tardif pour éviter la circularité
from typing import Optional
