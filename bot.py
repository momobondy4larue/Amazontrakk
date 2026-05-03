"""
bot.py — Bot Telegram principal avec toutes les commandes
"""
import logging
import asyncio
from datetime import datetime
from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup,
    BotCommand, InputMediaPhoto,
)
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    ContextTypes, MessageHandler, filters,
)
from telegram.constants import ParseMode

from config import config
from database import (
    init_db, get_or_create_user, update_user, get_user_plan,
    save_deal, deal_already_sent, mark_deal_sent, can_user_receive_alert,
    increment_alert_count, get_all_active_users, get_recent_deals,
    get_global_stats,
)
from scraper import fetch_all_deals, deal_matches_user, MERCHANT_LOGOS
from subscription import format_plan_message, PLANS, create_checkout_session

logger = logging.getLogger(__name__)

# ─── FORMATAGE DES MESSAGES ───────────────────────────────────────────────────

def format_deal_message(deal: dict) -> str:
    merchant = deal.get("merchant", "Autre")
    emoji = MERCHANT_LOGOS.get(merchant.lower(), "🛒")
    price = deal.get("price")
    original = deal.get("original_price")
    discount = deal.get("discount_pct", 0)
    temp = deal.get("temperature", 0)

    lines = [f"🔥 *{deal['title'][:100]}*\n"]

    if price and original:
        lines.append(f"💰 ~~{original:.2f}€~~ → *{price:.2f}€*  (-{discount}%)")
    elif price:
        lines.append(f"💰 *{price:.2f}€*  (-{discount}%)")
    elif discount:
        lines.append(f"💰 *Réduction : -{discount}%*")

    if temp > 0:
        fire = "🔥" * min(int(temp / 100) + 1, 5)
        lines.append(f"🌡 Popularité : {fire} ({temp}°)")

    lines.append(f"\n{emoji} Marchand : *{merchant}*")

    if deal.get("description"):
        desc = deal["description"][:120].strip()
        lines.append(f"📝 _{desc}..._")

    source = deal.get("source", "").capitalize()
    lines.append(f"\n🔗 [Voir l'offre]({deal['url']})")
    lines.append(f"_Source : {source}_")

    return "\n".join(lines)


def build_main_keyboard(plan: str) -> InlineKeyboardMarkup:
    buttons = [
        [
            InlineKeyboardButton("📊 Mon profil", callback_data="profile"),
            InlineKeyboardButton("⚙️ Mes filtres", callback_data="filters"),
        ],
        [
            InlineKeyboardButton("🔥 Meilleurs deals", callback_data="best_deals"),
            InlineKeyboardButton("📦 Catégories", callback_data="categories"),
        ],
    ]
    if plan == "free":
        buttons.append([
            InlineKeyboardButton("⭐ Passer Premium — 4.99€/mois", callback_data="upgrade")
        ])
    else:
        buttons.append([
            InlineKeyboardButton("👑 Passer VIP — 9.99€/mois", callback_data="upgrade_vip")
        ])
    return InlineKeyboardMarkup(buttons)


# ─── COMMANDES ────────────────────────────────────────────────────────────────

async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    db_user = get_or_create_user(user.id, user.username, user.first_name)
    plan = get_user_plan(user.id)
    plan_label = {"free": "🆓 Gratuit", "premium": "🥈 Premium", "vip": "👑 VIP"}.get(plan, "Gratuit")

    text = (
        f"👋 Bienvenue *{user.first_name}* sur *DealBot France* !\n\n"
        f"🤖 Je surveille en continu les *20 plus grands sites e-commerce français* "
        f"et t'envoie les meilleures promos en temps réel.\n\n"
        f"📊 Ton plan actuel : *{plan_label}*\n\n"
        f"🛒 Sites surveillés :\n"
        f"Amazon · Cdiscount · Fnac · Darty · Boulanger · Leroy Merlin\n"
        f"Decathlon · Zalando · Veepee · Rakuten · LDLC · Back Market\n"
        f"La Redoute · Cultura · Micromania · Rue du Commerce et plus...\n\n"
        f"Utilise les boutons ci-dessous pour configurer tes alertes 👇"
    )

    await update.message.reply_text(
        text,
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=build_main_keyboard(plan),
    )


async def cmd_help(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    text = (
        "📖 *Commandes disponibles :*\n\n"
        "/start — Menu principal\n"
        "/deals — Voir les meilleurs deals maintenant\n"
        "/profil — Ton profil et abonnement\n"
        "/filtres — Configurer tes préférences\n"
        "/categories — Choisir tes catégories\n"
        "/premium — Voir les plans payants\n"
        "/pause — Mettre en pause les alertes\n"
        "/help — Afficher cette aide\n\n"
        "💡 *Astuce :* Plus ton plan est élevé, plus tu reçois des offres tôt et avec des remises plus faibles !"
    )
    await update.message.reply_text(text, parse_mode=ParseMode.MARKDOWN)


async def cmd_deals(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    db_user = get_or_create_user(user_id)
    plan = get_user_plan(user_id)

    await update.message.reply_text("🔍 Recherche des meilleurs deals...")
    deals = get_recent_deals(hours=24)

    matching = [d for d in deals if deal_matches_user(d, {**db_user, "plan": plan})]
    matching.sort(key=lambda d: d.get("temperature", 0), reverse=True)
    top = matching[:5]

    if not top:
        await update.message.reply_text(
            "😕 Aucun deal trouvé pour tes critères actuels.\n"
            "Essaie de baisser ton seuil de réduction dans /filtres"
        )
        return

    await update.message.reply_text(f"🎯 *Top {len(top)} deals pour toi :*", parse_mode=ParseMode.MARKDOWN)
    for deal in top:
        msg = format_deal_message(deal)
        try:
            if deal.get("image_url"):
                await update.message.reply_photo(
                    photo=deal["image_url"],
                    caption=msg,
                    parse_mode=ParseMode.MARKDOWN,
                )
            else:
                await update.message.reply_text(msg, parse_mode=ParseMode.MARKDOWN)
        except Exception:
            await update.message.reply_text(msg, parse_mode=ParseMode.MARKDOWN)
        await asyncio.sleep(0.5)


async def cmd_profil(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    db_user = get_or_create_user(user_id)
    plan = get_user_plan(user_id)
    plan_label = {"free": "🆓 Gratuit", "premium": "🥈 Premium", "vip": "👑 VIP"}.get(plan)

    cats = db_user.get("categories", "tous")
    cats_display = cats.replace(",", ", ")

    expires = db_user.get("plan_expires")
    expires_text = f"Expire le : {expires[:10]}" if expires else ""

    alerts = db_user.get("alerts_today", 0)
    limit = {"free": "5", "premium": "∞", "vip": "∞"}.get(plan, "5")

    text = (
        f"👤 *Ton profil*\n\n"
        f"📛 Nom : {update.effective_user.first_name}\n"
        f"🎟 Plan : *{plan_label}*  {expires_text}\n"
        f"🔔 Alertes aujourd'hui : {alerts}/{limit}\n"
        f"📦 Catégories : {cats_display}\n"
        f"💯 Réduction minimum : {db_user.get('min_discount', 50)}%\n"
        f"📅 Membre depuis : {db_user.get('created_at', '')[:10]}"
    )

    buttons = [[InlineKeyboardButton("⭐ Upgrader mon plan", callback_data="upgrade")]]
    await update.message.reply_text(
        text,
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=InlineKeyboardMarkup(buttons),
    )


async def cmd_premium(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    text = format_plan_message()
    buttons = [
        [InlineKeyboardButton("🥈 Passer Premium — 4.99€/mois", callback_data="buy_premium")],
        [InlineKeyboardButton("👑 Passer VIP — 9.99€/mois", callback_data="buy_vip")],
    ]
    await update.message.reply_text(
        text,
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=InlineKeyboardMarkup(buttons),
    )


async def cmd_pause(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    db_user = get_or_create_user(user_id)
    current = db_user.get("active", 1)
    new_state = 0 if current else 1
    update_user(user_id, active=new_state)
    if new_state == 0:
        await update.message.reply_text("⏸ Alertes mises en pause. Utilise /pause pour reprendre.")
    else:
        await update.message.reply_text("▶️ Alertes réactivées ! Tu vas recevoir les prochains deals.")


# ─── CALLBACKS BOUTONS ────────────────────────────────────────────────────────

async def callback_handler(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user_id = query.from_user.id
    data = query.data

    if data == "profile":
        await cmd_profil(update, ctx)

    elif data == "best_deals":
        # Fake update pour réutiliser cmd_deals
        update.message = query.message
        await cmd_deals(update, ctx)

    elif data == "upgrade":
        await cmd_premium(update, ctx)

    elif data in ("buy_premium", "buy_vip"):
        plan = "premium" if data == "buy_premium" else "vip"
        # Génère URL de paiement Stripe
        checkout_url = create_checkout_session(
            user_id, plan,
            success_url="https://t.me/TonBot?start=paid",
            cancel_url="https://t.me/TonBot"
        )
        if checkout_url:
            buttons = [[InlineKeyboardButton("💳 Payer maintenant", url=checkout_url)]]
            await query.message.reply_text(
                f"🔗 Clique ci-dessous pour payer en sécurité via Stripe :",
                reply_markup=InlineKeyboardMarkup(buttons),
            )
        else:
            await query.message.reply_text(
                "⚠️ Stripe non configuré. Contacte l'admin pour activer les paiements."
            )

    elif data == "categories":
        cats_buttons = [
            [
                InlineKeyboardButton("💻 Tech", callback_data="cat_tech"),
                InlineKeyboardButton("🎮 Jeux", callback_data="cat_jeux"),
                InlineKeyboardButton("🏠 Maison", callback_data="cat_maison"),
            ],
            [
                InlineKeyboardButton("👗 Mode", callback_data="cat_mode"),
                InlineKeyboardButton("⚽ Sport", callback_data="cat_sport"),
                InlineKeyboardButton("💄 Beauté", callback_data="cat_beaute"),
            ],
            [
                InlineKeyboardButton("🌟 Toutes", callback_data="cat_tous"),
            ],
        ]
        await query.message.reply_text(
            "📦 *Choisis tes catégories :*\n_(tu peux en choisir plusieurs)_",
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=InlineKeyboardMarkup(cats_buttons),
        )

    elif data.startswith("cat_"):
        cat = data[4:]
        db_user = get_or_create_user(user_id)
        current_cats = (db_user.get("categories") or "tous").split(",")

        if cat == "tous":
            new_cats = "tous"
        else:
            if "tous" in current_cats:
                current_cats = []
            if cat in current_cats:
                current_cats.remove(cat)
            else:
                current_cats.append(cat)
            new_cats = ",".join(current_cats) if current_cats else "tous"

        update_user(user_id, categories=new_cats)
        await query.message.reply_text(
            f"✅ Catégories mises à jour : *{new_cats.replace(',', ', ')}*",
            parse_mode=ParseMode.MARKDOWN,
        )

    elif data == "filters":
        db_user = get_or_create_user(user_id)
        discount_buttons = [
            [
                InlineKeyboardButton("≥10%", callback_data="disc_10"),
                InlineKeyboardButton("≥20%", callback_data="disc_20"),
                InlineKeyboardButton("≥30%", callback_data="disc_30"),
            ],
            [
                InlineKeyboardButton("≥40%", callback_data="disc_40"),
                InlineKeyboardButton("≥50%", callback_data="disc_50"),
                InlineKeyboardButton("≥70%", callback_data="disc_70"),
            ],
        ]
        await query.message.reply_text(
            f"⚙️ *Réduction minimum actuelle : {db_user.get('min_discount', 50)}%*\n\nChoisis ton seuil :",
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=InlineKeyboardMarkup(discount_buttons),
        )

    elif data.startswith("disc_"):
        plan = get_user_plan(user_id)
        pct = int(data[5:])
        min_allowed = {"free": 50, "premium": 20, "vip": 10}.get(plan, 50)
        if pct < min_allowed:
            await query.message.reply_text(
                f"⚠️ Ton plan *{plan}* ne permet pas de descendre sous *{min_allowed}%*.\n"
                f"Passe à un plan supérieur pour débloquer des seuils plus bas !",
                parse_mode=ParseMode.MARKDOWN,
            )
        else:
            update_user(user_id, min_discount=pct)
            await query.message.reply_text(f"✅ Seuil mis à jour : réductions ≥ *{pct}%*", parse_mode=ParseMode.MARKDOWN)


# ─── TÂCHE DE FOND : ENVOI DES ALERTES ───────────────────────────────────────

async def send_deal_alerts(app: Application):
    """Appelé toutes les 5 minutes : cherche les nouveaux deals et notifie les users."""
    logger.info("⏱ Démarrage du cycle de scraping...")
    try:
        deals = fetch_all_deals()
        new_count = 0
        for deal in deals:
            if save_deal(deal):
                new_count += 1

        logger.info(f"📦 {new_count} nouveaux deals enregistrés")

        users = get_all_active_users()
        sent_total = 0

        for user in users:
            telegram_id = user["telegram_id"]
            plan = get_user_plan(telegram_id)
            user_with_plan = {**user, "plan": plan}

            for deal in sorted(deals, key=lambda d: d.get("temperature", 0), reverse=True):
                if not can_user_receive_alert(telegram_id):
                    break
                if deal_already_sent(telegram_id, deal["deal_id"]):
                    continue
                if not deal_matches_user(deal, user_with_plan):
                    continue

                try:
                    msg = format_deal_message(deal)
                    if deal.get("image_url"):
                        await app.bot.send_photo(
                            chat_id=telegram_id,
                            photo=deal["image_url"],
                            caption=msg,
                            parse_mode=ParseMode.MARKDOWN,
                        )
                    else:
                        await app.bot.send_message(
                            chat_id=telegram_id,
                            text=msg,
                            parse_mode=ParseMode.MARKDOWN,
                            disable_web_page_preview=False,
                        )
                    mark_deal_sent(telegram_id, deal["deal_id"])
                    increment_alert_count(telegram_id)
                    sent_total += 1
                    await asyncio.sleep(0.3)
                except Exception as e:
                    if "blocked" in str(e).lower() or "deactivated" in str(e).lower():
                        update_user(telegram_id, active=0)
                    logger.warning(f"Erreur envoi user {telegram_id}: {e}")

        logger.info(f"✅ Cycle terminé — {sent_total} alertes envoyées")

    except Exception as e:
        logger.error(f"❌ Erreur cycle alertes: {e}")


# ─── COMMANDE ADMIN ───────────────────────────────────────────────────────────

async def cmd_admin(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if user_id not in config.ADMIN_IDS:
        return

    stats = get_global_stats()
    text = (
        "📊 *Statistiques Admin*\n\n"
        f"👥 Utilisateurs total : {stats['total_users']}\n"
        f"⭐ Abonnés payants : {stats['premium_users']}\n"
        f"🔥 Deals trouvés (24h) : {stats['deals_last_24h']}\n"
        f"📨 Alertes envoyées (24h) : {stats['alerts_sent_24h']}\n"
        f"💰 Revenu estimé : {stats['premium_users'] * config.PREMIUM_PRICE_EUR:.2f}€/mois"
    )
    await update.message.reply_text(text, parse_mode=ParseMode.MARKDOWN)


# ─── LANCEMENT DU BOT ─────────────────────────────────────────────────────────

def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        handlers=[
            logging.StreamHandler(),
            logging.FileHandler("logs/bot.log"),
        ],
    )

    init_db()
    logger.info("🚀 Démarrage de DealBot France...")

    app = Application.builder().token(config.TELEGRAM_TOKEN).build()

    # Commandes
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(CommandHandler("deals", cmd_deals))
    app.add_handler(CommandHandler("profil", cmd_profil))
    app.add_handler(CommandHandler("premium", cmd_premium))
    app.add_handler(CommandHandler("pause", cmd_pause))
    app.add_handler(CommandHandler("admin", cmd_admin))
    app.add_handler(CallbackQueryHandler(callback_handler))

    # Tâche répétée toutes les 5 minutes
    app.job_queue.run_repeating(
        lambda ctx: asyncio.create_task(send_deal_alerts(app)),
        interval=config.CHECK_INTERVAL_SECONDS,
        first=10,
    )

    # Définit les commandes visibles dans Telegram
    async def set_commands(app):
        await app.bot.set_my_commands([
            BotCommand("start", "🏠 Menu principal"),
            BotCommand("deals", "🔥 Meilleurs deals maintenant"),
            BotCommand("profil", "👤 Mon profil"),
            BotCommand("premium", "⭐ Plans d'abonnement"),
            BotCommand("filtres", "⚙️ Mes filtres"),
            BotCommand("pause", "⏸ Pause / Reprendre les alertes"),
            BotCommand("help", "📖 Aide"),
        ])

    app.post_init = set_commands

    logger.info("✅ Bot prêt — polling démarré")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
