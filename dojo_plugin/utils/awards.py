import datetime

from CTFd.cache import cache
from CTFd.models import db, Users
from flask import url_for

from .discord import DiscordChannels, send_channel_message
from ..models import Dojos, Belts, Emojis, DojoChallenges, DiscordUsers


BELT_ORDER = [ "orange", "yellow", "green", "purple", "blue", "brown", "red", "black" ]
BELT_REQUIREMENTS = {
    "orange": "welcome",
    "yellow": "pwntools",
    "green": "saffron",
    "purple": "viridian",
    "blue": "leagueconference",
}

def belt_asset(color):
    belt = color + ".png" if color in BELT_REQUIREMENTS else "white.png"
    return url_for("views.themes", path=f"img/dojo/{belt}")

def get_user_emojis(user):
    emojis = [ ]
    for dojo in Dojos.query.all():
        emoji = dojo.award and dojo.award.get('emoji', None)
        if not emoji:
            continue
        
        award_at = dojo.award.get('award_at')
        if award_at is not None:
            # New logic: Award based on number of solves
            solves_count = dojo.solves(user=user).count()
            if solves_count >= award_at:
                emojis.append((emoji, dojo.name, dojo.hex_dojo_id))
        else:
            # Old logic: Award based on full completion
            if dojo.completed(user):
                emojis.append((emoji, dojo.name, dojo.hex_dojo_id))

    return emojis

def get_belts():
    result = dict(dates={}, users={}, ranks={})
    for color in reversed(BELT_ORDER):
        result["dates"][color] = {}
        result["ranks"][color] = []

    belts = (
        Belts.query
        .join(Users)
        .filter(Belts.name.in_(BELT_ORDER), ~Users.hidden)
        .with_entities(
            Belts.date,
            Belts.name.label("color"),
            Users.id.label("user_id"),
            Users.name.label("handle"),
            Users.website.label("site"),
        )
    ).all()
    belts.sort(key=lambda belt: (-BELT_ORDER.index(belt.color), belt.date))

    for belt in belts:
        result["dates"][belt.color][belt.user_id] = str(belt.date)
        if belt.user_id not in result["users"]:
            result["users"][belt.user_id] = dict(
                handle=belt.handle,
                site=belt.site,
                color=belt.color,
                date=str(belt.date)
            )
            result["ranks"][belt.color].append(belt.user_id)

    return result

def get_viewable_emojis(user):
    result = { }
    viewable_dojo_urls = {
        dojo.hex_dojo_id: url_for("pwncollege_dojo.listing", dojo=dojo.reference_id)
        for dojo in Dojos.viewable(user=user).where(Dojos.data["type"] != "example")
    }
    emojis = (
        Emojis.query
        .join(Users)
        .filter(~Users.hidden, db.or_(Emojis.category.in_(viewable_dojo_urls.keys()), Emojis.category == None))
        .order_by(Emojis.date)
        .with_entities(
            Emojis.name,
            Emojis.description,
            Emojis.category,
            Users.id.label("user_id"),
        )
    )
    for emoji in emojis:
        result.setdefault(emoji.user_id, []).append({
            "text": emoji.description,
            "emoji": emoji.name,
            "count": 1,
            "url": viewable_dojo_urls.get(emoji.category, "#"),
        })
    return result

def update_awards(user, challenge):
    current_belts = [belt.name for belt in Belts.query.filter_by(user=user)]
    for belt, dojo_id in BELT_REQUIREMENTS.items():
        if belt in current_belts:
            continue
        dojo = Dojos.query.filter(Dojos.official, Dojos.id == dojo_id).first()
        if not (dojo and dojo.completed(user)):
            break
        db.session.add(Belts(user=user, name=belt))
        db.session.commit()
        current_belts.append(belt)

    dojo_challenge = DojoChallenges.query.filter_by(challenge_id=challenge.id).first()
    if dojo_challenge:
        award = dojo_challenge.module.name

        # Discord notification
        discord_user = DiscordUsers.query.filter_by(user_id=user.id).first()
        if discord_user:
            discord_mention = f"<@{discord_user.discord_id}>"
            message = f"{discord_mention} 恭喜 {user.name} 完成 《{award}》 ！:tada:"
            send_channel_message(message, DiscordChannels.AWARD)

        # Email notification
        try:
            from .mail import send_email
            if user.email:
                dojo_name = dojo_challenge.module.dojo.name
                subject = "【pwn.hust.college】恭喜你获得新的道馆徽章"
                body = (
                    f"{user.name}，你好！\n\n"
                    f"恭喜你在 pwn.hust.college 平台成功通过了新的挑战，"
                    f"获得了以下道馆徽章：\n\n"
                    f"　　徽章：{award}\n"
                    f"　　道馆：{dojo_name}\n\n"
                    f"继续挑战更多关卡，收集全部徽章，"
                    f"向神奇宝贝联盟大会前进吧！\n\n"
                    f"https://pwn.hust.college"
                )
                send_email(user.email, subject, body)
            else:
                logger.debug("User %s has no email, skipping award notification", user.name)
        except Exception:
            logger.exception("Failed to send award email to %s", user.name)

    # Emoji Sync Logic
    should_have = {
        dojo_id: (emoji, dojo_name)
        for emoji, dojo_name, dojo_id in get_user_emojis(user)
    }
    has = {
        award.category: award
        for award in Emojis.query.filter_by(user_id=user.id).all()
        if award.category is not None
    }

    to_delete = set(has.keys()) - set(should_have.keys())
    for dojo_id in to_delete:
        db.session.delete(has[dojo_id])

    to_update = set(has.keys()) & set(should_have.keys())
    for dojo_id in to_update:
        award = has[dojo_id]
        correct_emoji, correct_dojo_name = should_have[dojo_id]
        if award.name != correct_emoji:
            award.name = correct_emoji
            award.description = f"Awarded for completing the {correct_dojo_name} dojo."

    to_add = set(should_have.keys()) - set(has.keys())
    for dojo_id in to_add:
        emoji, dojo_name = should_have[dojo_id]
        db.session.add(Emojis(user=user, name=emoji, description=f"Awarded for completing the {dojo_name} dojo.", category=dojo_id))

    db.session.commit()
