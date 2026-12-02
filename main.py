import asyncio
import html
import logging
import os
import re
import sqlite3
import time
from datetime import datetime, timedelta, timezone

import aiohttp
from aiohttp import web
from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import CommandStart
from aiogram.filters.chat_member_updated import ChatMemberUpdatedFilter, JOIN_TRANSITION
from aiogram.types import (
    CallbackQuery,
    ChatMemberUpdated,
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

logging.basicConfig(level=logging.INFO)

# ---------- Настройки (задаются в Render -> Environment) ----------
BOT_TOKEN = os.environ["BOT_TOKEN"]
ADMIN_IDS = {int(x) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip()}
CLAN_LINK = os.getenv("CLAN_LINK", "https://www.roblox.com/")
TAG = os.getenv("CLAN_TAG", "DS")
EXAMPLE_PHOTO = os.getenv("EXAMPLE_PHOTO", "example.jpg")  # фото-пример лежит в корне
PORT = int(os.getenv("PORT", "10000"))
BATCH_SIZE = 5
BATCH_PAUSE = 3  # секунд между пачками отметок

# Радар: фразы "ищу клан", "хочу в клан", "возьмите в клан", "looking for clan"
RADAR_RE = re.compile(
    r"\b(ищу|ищем|хочу|возьм\w+|берете|берёте|принимаете|нужен|нужна|подскажите|кто возьм\w+)\b.{0,30}\bклан\w*"
    r"|\b(looking for|want to join|need|joining|join)\b.{0,20}\bclan\b",
    re.I | re.S,
)

# Reddit (необязательно): https://www.reddit.com/prefs/apps -> создать app типа "script"
REDDIT_CLIENT_ID = os.getenv("REDDIT_CLIENT_ID")
REDDIT_CLIENT_SECRET = os.getenv("REDDIT_CLIENT_SECRET")
REDDIT_QUERY = os.getenv("REDDIT_QUERY", 'roblox (clan OR "ищу клан" OR "looking for a clan" OR "clan recruitment")')
REDDIT_INTERVAL = int(os.getenv("REDDIT_INTERVAL", "600"))

# YouTube (необязательно): ключ YouTube Data API v3 из Google Cloud
YOUTUBE_API_KEY = os.getenv("YOUTUBE_API_KEY")
YT_QUERY = os.getenv("YT_QUERY", "fling things and people")
YT_INTERVAL = int(os.getenv("YT_INTERVAL", "3600"))

# ---------- База (SQLite, файл в корне) ----------
db = sqlite3.connect("members.db")
db.execute(
    """CREATE TABLE IF NOT EXISTS members (
        chat_id INTEGER, user_id INTEGER, name TEXT, username TEXT,
        approved INTEGER DEFAULT 0, PRIMARY KEY (chat_id, user_id))"""
)
db.execute("CREATE TABLE IF NOT EXISTS seen (key TEXT PRIMARY KEY, ts INTEGER)")
db.commit()


def is_new(key, ttl=None):
    """True, если ключ ещё не встречался (или встречался раньше, чем ttl секунд назад)."""
    now = int(time.time())
    row = db.execute("SELECT ts FROM seen WHERE key=?", (key,)).fetchone()
    if row and (ttl is None or now - row[0] < ttl):
        return False
    db.execute("INSERT OR REPLACE INTO seen (key, ts) VALUES (?, ?)", (key, now))
    db.commit()
    return True


def remember(chat_id, user):
    if user.is_bot:
        return
    db.execute(
        """INSERT INTO members (chat_id, user_id, name, username) VALUES (?,?,?,?)
           ON CONFLICT(chat_id, user_id) DO UPDATE SET name=excluded.name, username=excluded.username""",
        (chat_id, user.id, user.full_name, user.username),
    )
    db.commit()


bot = Bot(BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher()


# ---------- Набор: отметки + инструкция ----------
async def run_recruit(message: Message):
    chat_id = message.chat.id
    rows = db.execute(
        "SELECT user_id, name FROM members WHERE chat_id=? AND approved=0", (chat_id,)
    ).fetchall()
    if not rows:
        await message.answer("Пока я никого не знаю. Пусть все напишут любое сообщение в чат.")
        return

    await message.answer(f"Начинаю отмечать {len(rows)} чел. пачками по {BATCH_SIZE}…")
    for i in range(0, len(rows), BATCH_SIZE):
        batch = rows[i : i + BATCH_SIZE]
        mentions = " ".join(
            f'<a href="tg://user?id={uid}">{html.escape(name or "игрок")}</a>' for uid, name in batch
        )
        await message.answer(mentions)
        await asyncio.sleep(BATCH_PAUSE)

    me = await bot.get_me()
    text = (
        f"📢 <b>Набор в клан!</b>\n\n"
        f"1. В Roblox добавь <b>{TAG}</b> в конец своего ника (пример на фото).\n"
        f"2. Сделай скриншот профиля.\n"
        f"3. Нажми кнопку ниже и отправь скриншот боту — после проверки получишь ссылку на клан."
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="📸 Отправить скриншот", url=f"https://t.me/{me.username}?start=clan")]]
    )
    if os.path.exists(EXAMPLE_PHOTO):
        await message.answer_photo(FSInputFile(EXAMPLE_PHOTO), caption=text, reply_markup=kb)
    else:
        await message.answer(text, reply_markup=kb)


# Команда "!набор" — только для владельца (ADMIN_IDS)
@dp.message(
    F.text.func(lambda t: t.strip().lower() == "!набор"),
    F.chat.type.in_({"group", "supergroup"}),
)
async def ru_recruit(message: Message):
    if message.from_user and message.from_user.id in ADMIN_IDS:
        await run_recruit(message)


# ---------- Личка: скриншот -> проверка админом ----------
@dp.message(CommandStart(), F.chat.type == "private")
async def start(message: Message):
    await message.answer(
        f"Привет! Добавь <b>{TAG}</b> в конец ника в Roblox и пришли сюда скриншот профиля. "
        f"Админ проверит и пришлёт ссылку на клан."
    )


@dp.message(F.photo | F.document, F.chat.type == "private")
async def got_screenshot(message: Message):
    u = message.from_user
    if message.photo:
        file_id, send = message.photo[-1].file_id, bot.send_photo
    elif message.document and (message.document.mime_type or "").startswith("image/"):
        file_id, send = message.document.file_id, bot.send_document
    else:
        await message.answer("Пришли скриншот картинкой (обычным фото).")
        return
    kb = InlineKeyboardMarkup(
        inline_keyboard=[[
            InlineKeyboardButton(text="✅ Одобрить", callback_data=f"ok:{u.id}"),
            InlineKeyboardButton(text="❌ Отклонить", callback_data=f"no:{u.id}"),
        ]]
    )
    caption = f"Скрин от {html.escape(u.full_name)} (@{u.username or 'нет username'}), id {u.id}"
    sent = 0
    for admin in ADMIN_IDS:
        try:
            await send(admin, file_id, caption=caption, reply_markup=kb)
            sent += 1
        except Exception as e:
            logging.warning("Не смог написать админу %s: %s", admin, e)
    if sent:
        await message.answer("Скриншот отправлен на проверку ✅ Жди ответа.")
    else:
        await message.answer("Сейчас не получилось передать скрин админу. Попробуй позже.")


# Любое другое сообщение в личке — подсказка, чтобы бот никогда не молчал
@dp.message(F.chat.type == "private")
async def private_other(message: Message):
    await message.answer(f"Добавь {TAG} в конец ника в Roblox и пришли сюда скриншот профиля обычным фото.")


@dp.callback_query(F.data.regexp(r"^(ok|no):\d+$"))
async def decision(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Только для админов", show_alert=True)
        return
    action, uid = call.data.split(":")
    uid = int(uid)
    if action == "ok":
        db.execute("UPDATE members SET approved=1 WHERE user_id=?", (uid,))
        db.commit()
        await bot.send_message(uid, f"Одобрено! 🎉 Ссылка на клан:\n{CLAN_LINK}")
        status = "✅ Одобрено"
    else:
        await bot.send_message(uid, f"Скриншот не подошёл. Проверь, что <b>{TAG}</b> стоит в конце ника, и отправь заново.")
        status = "❌ Отклонено"
    await call.message.edit_caption(caption=f"{call.message.caption}\n\n{status}")
    await call.answer()


# ---------- Запоминаем участников + радар ----------
@dp.chat_member(ChatMemberUpdatedFilter(JOIN_TRANSITION))
async def on_join(event: ChatMemberUpdated):
    remember(event.chat.id, event.new_chat_member.user)


@dp.message(F.chat.type.in_({"group", "supergroup"}), F.text)
async def group_text(message: Message):
    if not message.from_user:
        return
    remember(message.chat.id, message.from_user)
    if message.from_user.id in ADMIN_IDS:
        return
    # один и тот же человек не чаще раза в сутки
    if RADAR_RE.search(message.text) and is_new(f"tg:{message.from_user.id}", ttl=86400):
        u = message.from_user
        await notify_admins(
            f"🔎 <b>Telegram. Ищет клан:</b> {html.escape(u.full_name)} "
            f"(@{u.username or 'нет username'})\n«{html.escape(message.text[:200])}»\n{message.get_url() or ''}"
        )


@dp.message(F.chat.type.in_({"group", "supergroup"}))
async def group_other(message: Message):
    if message.from_user:
        remember(message.chat.id, message.from_user)


# ---------- Радары: Reddit и YouTube ----------
async def notify_admins(text: str):
    for admin in ADMIN_IDS:
        try:
            await bot.send_message(admin, text, disable_web_page_preview=True)
        except Exception as e:
            logging.warning("Не смог написать админу %s: %s", admin, e)


async def reddit_radar():
    if not (REDDIT_CLIENT_ID and REDDIT_CLIENT_SECRET):
        logging.info("Reddit-радар выключен (нет REDDIT_CLIENT_ID/SECRET)")
        return
    token, expires = None, 0.0
    async with aiohttp.ClientSession(headers={"User-Agent": "clan-radar/1.0"}) as session:
        while True:
            try:
                if not token or time.time() > expires:
                    async with session.post(
                        "https://www.reddit.com/api/v1/access_token",
                        auth=aiohttp.BasicAuth(REDDIT_CLIENT_ID, REDDIT_CLIENT_SECRET),
                        data={"grant_type": "client_credentials"},
                    ) as r:
                        d = await r.json()
                    token = d["access_token"]
                    expires = time.time() + d.get("expires_in", 3600) - 60
                async with session.get(
                    "https://oauth.reddit.com/search",
                    headers={"Authorization": f"bearer {token}"},
                    params={"q": REDDIT_QUERY, "sort": "new", "t": "day", "limit": 25},
                ) as r:
                    data = await r.json()
                for ch in data["data"]["children"]:
                    p = ch["data"]
                    text = f"{p.get('title', '')} {p.get('selftext', '')}"
                    if not RADAR_RE.search(text) or not is_new("reddit:" + p["id"]):
                        continue
                    await notify_admins(
                        f"🔎 <b>Reddit. Ищет клан:</b> u/{html.escape(p.get('author', '?'))}\n"
                        f"{html.escape(p.get('title', '')[:200])}\nhttps://www.reddit.com{p['permalink']}"
                    )
            except Exception as e:
                logging.warning("Reddit-радар: %s", e)
            await asyncio.sleep(REDDIT_INTERVAL)


async def youtube_radar():
    if not YOUTUBE_API_KEY:
        logging.info("YouTube-радар выключен (нет YOUTUBE_API_KEY)")
        return
    base = "https://www.googleapis.com/youtube/v3"
    async with aiohttp.ClientSession() as session:
        while True:
            try:
                now = datetime.now(timezone.utc)
                async with session.get(f"{base}/search", params={
                    "part": "id", "q": YT_QUERY, "type": "video", "order": "viewCount",
                    "maxResults": 10, "relevanceLanguage": "ru", "key": YOUTUBE_API_KEY,
                    "publishedAfter": (now - timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                }) as r:
                    videos = [i["id"]["videoId"] for i in (await r.json()).get("items", [])]
                for vid in videos:
                    async with session.get(f"{base}/commentThreads", params={
                        "part": "snippet", "videoId": vid, "order": "time", "maxResults": 50,
                        "textFormat": "plainText", "key": YOUTUBE_API_KEY,
                    }) as r:
                        if r.status != 200:  # комментарии выключены и т.п.
                            continue
                        items = (await r.json()).get("items", [])
                    for it in items:
                        c = it["snippet"]["topLevelComment"]
                        sn = c["snippet"]
                        posted = datetime.fromisoformat(sn["publishedAt"].replace("Z", "+00:00"))
                        if now - posted > timedelta(days=7):
                            continue
                        if not RADAR_RE.search(sn["textDisplay"]) or not is_new("yt:" + c["id"]):
                            continue
                        await notify_admins(
                            f"🔎 <b>YouTube. Ищет клан:</b> {html.escape(sn['authorDisplayName'])}\n"
                            f"«{html.escape(sn['textDisplay'][:200])}»\n"
                            f"https://www.youtube.com/watch?v={vid}&lc={c['id']}"
                        )
            except Exception as e:
                logging.warning("YouTube-радар: %s", e)
            await asyncio.sleep(YT_INTERVAL)


# ---------- Мини веб-сервер для Render ----------
async def health(_):
    return web.Response(text="ok")


async def main():
    app = web.Application()
    app.router.add_get("/", health)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", PORT).start()

    asyncio.create_task(reddit_radar())
    asyncio.create_task(youtube_radar())
    await bot.delete_webhook(drop_pending_updates=True)
    me = await bot.get_me()
    logging.info("Бот запущен: @%s, админы: %s", me.username, ADMIN_IDS)
    if not ADMIN_IDS:
        logging.warning("ADMIN_IDS пустой! Скрины и уведомления некому слать.")
    await notify_admins(f"✅ Бот @{me.username} запущен и работает.")
    await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())


if __name__ == "__main__":
    asyncio.run(main())
