"""
Mafia Telegram boti (aiogram 3.7+)

Ishga tushirish:
    1) pip install -r requirements.txt
    2) BOT_TOKEN ni environment'ga yoki bot.py yonidagi .env faylga yozing:
           BOT_TOKEN=123456:ABC...
    3) python bot.py
"""
import asyncio
import html
import logging
import os
import random
import re
import sqlite3
from collections import Counter
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Dict, List, Optional, Set

from aiogram import BaseMiddleware, Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ChatMemberStatus, ChatType, ParseMode
from aiogram.exceptions import (
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramRetryAfter,
)
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    BotCommand,
    CallbackQuery,
    ChatPermissions,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)
from aiogram.utils.keyboard import InlineKeyboardBuilder

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("mafia")


# ======================= SOZLAMALAR =======================
def load_env_file() -> None:
    p = Path(__file__).with_name(".env")
    if not p.exists():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


load_env_file()
BOT_TOKEN = os.environ.get("BOT_TOKEN")
if not BOT_TOKEN:
    raise SystemExit("BOT_TOKEN topilmadi. Uni environment yoki .env faylga yozing.")

ADMIN_IDS = {int(x) for x in os.environ.get("ADMIN_ID", "").replace(" ", "").split(",") if x.strip().isdigit()}
DB_PATH = os.environ.get("DB_PATH", str(Path(__file__).with_name("mafia_game.db")))

MIN_PLAYERS = 4
MAX_PLAYERS = 12
NIGHT_SECONDS = 45
NIGHT_MIN_SECONDS = 8
DAY_SECONDS = 45
VOTE_SECONDS = 30
VOTE_MIN_SECONDS = 5
MAX_DAYS = 20

REVIVE_PRICE = 50
VIP_PRICE = 200
WIN_COINS = 50
LOSE_COINS = 10
STEAL_AMOUNT = 20

bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher()
router = Router()
dp.include_router(router)
BOT_USERNAME = ""

FULL_PERMS = ChatPermissions(
    can_send_messages=True,
    can_send_audios=True,
    can_send_documents=True,
    can_send_photos=True,
    can_send_videos=True,
    can_send_video_notes=True,
    can_send_voice_notes=True,
    can_send_polls=True,
    can_send_other_messages=True,
    can_add_web_page_previews=True,
)
MUTED_PERMS = ChatPermissions(can_send_messages=False)


def esc(text: str) -> str:
    return html.escape(text or "")


# ======================= BAZA =======================
conn = sqlite3.connect(DB_PATH)
conn.row_factory = sqlite3.Row
conn.execute(
    """
CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    name TEXT,
    wins INTEGER DEFAULT 0,
    games_played INTEGER DEFAULT 0,
    coins INTEGER DEFAULT 100,
    revives INTEGER DEFAULT 1,
    vip INTEGER DEFAULT 0
)
"""
)
_cols = {r["name"] for r in conn.execute("PRAGMA table_info(users)")}
if "vip" not in _cols:
    conn.execute("ALTER TABLE users ADD COLUMN vip INTEGER DEFAULT 0")
if "banned" not in _cols:
    conn.execute("ALTER TABLE users ADD COLUMN banned INTEGER DEFAULT 0")
if "username" not in _cols:
    conn.execute("ALTER TABLE users ADD COLUMN username TEXT")
conn.execute(
    """
CREATE TABLE IF NOT EXISTS games_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER,
    winner TEXT,
    players INTEGER,
    humans INTEGER,
    finished_at TEXT DEFAULT CURRENT_TIMESTAMP
)
"""
)
conn.commit()


def get_or_create_user(user_id: int, name: str) -> sqlite3.Row:
    conn.execute("INSERT OR IGNORE INTO users (user_id, name) VALUES (?, ?)", (user_id, name))
    conn.execute("UPDATE users SET name = ? WHERE user_id = ?", (name, user_id))
    conn.commit()
    return conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()


def update_stats(user_id: int, won: bool) -> int:
    row = conn.execute("SELECT vip FROM users WHERE user_id = ?", (user_id,)).fetchone()
    if not row:
        return 0
    gain = (WIN_COINS if won else LOSE_COINS) * (2 if row["vip"] else 1)
    conn.execute(
        "UPDATE users SET wins = wins + ?, games_played = games_played + 1, coins = coins + ? WHERE user_id = ?",
        (1 if won else 0, gain, user_id),
    )
    conn.commit()
    return gain


def use_revive(user_id: int) -> bool:
    cur = conn.execute(
        "UPDATE users SET revives = revives - 1 WHERE user_id = ? AND revives > 0", (user_id,)
    )
    conn.commit()
    return cur.rowcount > 0


def is_banned(user_id: int) -> bool:
    row = conn.execute("SELECT banned FROM users WHERE user_id = ?", (user_id,)).fetchone()
    return bool(row and row["banned"])


def transfer_coins(src: int, dst: int, amount: int) -> int:
    row = conn.execute("SELECT coins FROM users WHERE user_id = ?", (src,)).fetchone()
    if not row:
        return 0
    amt = min(amount, row["coins"])
    if amt <= 0:
        return 0
    conn.execute("UPDATE users SET coins = coins - ? WHERE user_id = ?", (amt, src))
    conn.execute("UPDATE users SET coins = coins + ? WHERE user_id = ?", (amt, dst))
    conn.commit()
    return amt


# ======================= MODELLAR =======================
class Role(Enum):
    CITIZEN = "👨🏼 Tinch aholi"
    MAFIA = "🤵🏼 Mafia"
    DON = "🎩 Don (Mafia boshlig'i)"
    DOCTOR = "👨🏼‍⚕️ Doktor"
    DETECTIVE = "🕵🏼‍♂️ Komissar"
    MANIAC = "🔪 Manyak"
    BODYGUARD = "🛡 Tansoqchi"
    BLACKMAILER = "🗣 Shantajchi"
    THIEF = "🦹🏼 O'g'ri"


ROLE_DESC = {
    Role.CITIZEN: "Kunduzi muhokama qiling va mafiyani toping.",
    Role.MAFIA: "Tunda Don bilan birga kimnidir yo'q qilasiz.",
    Role.DON: "Mafia boshlig'isiz. Komissar sizni tinch aholi deb ko'radi.",
    Role.DOCTOR: "Har tun bitta odamni davolaysiz (o'zingizni ham mumkin).",
    Role.DETECTIVE: "Har tun bitta odamni tekshirasiz (Don tinch aholi bo'lib ko'rinadi).",
    Role.MANIAC: "Yolg'iz o'ynaysiz. Har tun bitta odamni o'ldirasiz.",
    Role.BODYGUARD: "Himoyalangan odamga hujum bo'lsa, uning o'rniga siz o'lasiz.",
    Role.BLACKMAILER: "Har tun bir kishini jim qilasiz: u kunduzi gapira va ovoz bera olmaydi.",
    Role.THIEF: "Har tun bitta o'yinchidan 20 tanga o'g'irlaysiz.",
}


class Difficulty(Enum):
    EASY = ("🟢 Oson", 1)
    MEDIUM = ("🟡 O'rta", 2)
    HARD = ("🟠 Qiyin", 3)
    INSANE = ("🔴 Juda qiyin", 4)


class Phase(Enum):
    LOBBY = "lobby"
    STARTING = "starting"
    NIGHT = "night"
    DAY = "day"
    VOTING = "voting"


class Winner(Enum):
    TOWN = "town"
    MAFIA = "mafia"
    MANIAC = "maniac"
    DRAW = "draw"


WINNER_TEXT = {
    Winner.TOWN: "🎉 <b>Tinch aholi g'alaba qozondi!</b>",
    Winner.MAFIA: "🩸 <b>Mafia g'alaba qozondi!</b>",
    Winner.MANIAC: "🔪 <b>Manyak g'alaba qozondi!</b>",
    Winner.DRAW: "💀 <b>Durang!</b>",
}

# rol -> (harakat turi, so'rov matni)
ROLE_ACTION = {
    Role.DON: ("kill", "🔫 Kimni yo'q qilamiz?"),
    Role.MAFIA: ("kill", "🔫 Kimni yo'q qilamiz?"),
    Role.DOCTOR: ("heal", "💉 Kimni davolaysiz?"),
    Role.BODYGUARD: ("guard", "🛡 Kimni qo'riqlaysiz?"),
    Role.BLACKMAILER: ("silence", "🗣 Kimni jim qilasiz?"),
    Role.THIEF: ("steal", "🦹🏼 Kimdan tanga o'g'irlaysiz?"),
    Role.MANIAC: ("maniac", "🔪 Kimni ovlaysiz?"),
    Role.DETECTIVE: ("check", "🔍 Kimni tekshirasiz?"),
}


@dataclass
class Player:
    user_id: int
    name: str
    role: Optional[Role] = None
    is_alive: bool = True
    is_bot: bool = False
    silenced: bool = False


@dataclass
class Game:
    chat_id: int
    host_id: int
    phase: Phase = Phase.LOBBY
    difficulty: Difficulty = Difficulty.MEDIUM
    players: Dict[int, Player] = field(default_factory=dict)
    night: Dict[str, Dict[int, int]] = field(default_factory=dict)
    votes: Dict[int, int] = field(default_factory=dict)
    day_count: int = 0
    known_mafias: Set[int] = field(default_factory=set)
    checked: Set[int] = field(default_factory=set)
    expected: Set[int] = field(default_factory=set)
    acted: Set[int] = field(default_factory=set)
    event: asyncio.Event = field(default_factory=asyncio.Event)
    orig_perms: Optional[ChatPermissions] = None
    perms_changed: bool = False
    task: Optional["asyncio.Task"] = None


games: Dict[int, Game] = {}
user_game_map: Dict[int, int] = {}

BOT_NAMES = [
    "🤖 Sardor_AI", "🤖 Malika_AI", "🤖 Jasur_AI", "🤖 Aziza_AI",
    "🤖 Bekzod_AI", "🤖 Nilufar_AI", "🤖 Timur_AI", "🤖 Madina_AI",
    "🤖 Jamshid_AI", "🤖 Ziyoda_AI", "🤖 Oybek_AI", "🤖 Shahlo_AI",
]


# ======================= YORDAMCHI FUNKSIYALAR =======================
def alive_players(game: Game) -> List[Player]:
    return [p for p in game.players.values() if p.is_alive]


def is_mafia_team(role: Optional[Role]) -> bool:
    return role in (Role.MAFIA, Role.DON)


def assign_roles(game: Game) -> None:
    players = list(game.players.values())
    random.shuffle(players)
    count = len(players)
    roles = [Role.DON, Role.DOCTOR, Role.DETECTIVE]
    extras = [
        (5, Role.BODYGUARD), (6, Role.MANIAC), (7, Role.MAFIA),
        (8, Role.BLACKMAILER), (9, Role.THIEF), (10, Role.MAFIA),
    ]
    for need, role in extras:
        if count >= need:
            roles.append(role)
    while len(roles) < count:
        roles.append(Role.CITIZEN)
    roles = roles[:count]
    random.shuffle(roles)
    for p, r in zip(players, roles):
        p.role = r


def check_winner(game: Game) -> Optional[Winner]:
    alive = alive_players(game)
    mafia = sum(1 for p in alive if is_mafia_team(p.role))
    maniac = sum(1 for p in alive if p.role == Role.MANIAC)
    town = len(alive) - mafia - maniac
    if not alive:
        return Winner.DRAW
    if mafia == 0 and maniac == 0:
        return Winner.TOWN
    if mafia == 0 and maniac > 0 and town <= 1:
        return Winner.MANIAC
    if maniac == 0 and mafia >= town:
        return Winner.MAFIA
    return None


async def safe_send(chat_id: int, text: str, **kw) -> bool:
    for _ in range(2):
        try:
            await bot.send_message(chat_id, text, **kw)
            return True
        except TelegramRetryAfter as e:
            await asyncio.sleep(e.retry_after)
        except (TelegramForbiddenError, TelegramBadRequest):
            return False
        except Exception:
            log.exception("send_message xatosi")
            return False
    return False


async def safe_edit(message: Message, text: str, reply_markup=None) -> None:
    try:
        await message.edit_text(text, reply_markup=reply_markup)
    except TelegramBadRequest:
        pass
    except Exception:
        log.exception("edit_text xatosi")


async def is_chat_admin(chat_id: int, user_id: int) -> bool:
    try:
        m = await bot.get_chat_member(chat_id, user_id)
        return m.status in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.CREATOR)
    except Exception:
        return False


async def set_group_perms(chat_id: int, perms: ChatPermissions) -> None:
    try:
        await bot.set_chat_permissions(chat_id, perms)
    except Exception as e:
        log.warning("set_chat_permissions: %s", e)


async def restrict_user(chat_id: int, user_id: int) -> None:
    try:
        await bot.restrict_chat_member(chat_id, user_id, permissions=MUTED_PERMS)
    except Exception as e:
        log.debug("restrict_chat_member: %s", e)


async def unrestrict_user(game: Game, user_id: int) -> None:
    try:
        await bot.restrict_chat_member(
            game.chat_id, user_id, permissions=game.orig_perms or FULL_PERMS
        )
    except Exception as e:
        log.debug("unrestrict: %s", e)


async def wait_event(event: asyncio.Event, timeout: float) -> None:
    try:
        await asyncio.wait_for(event.wait(), timeout)
    except asyncio.TimeoutError:
        pass


def players_keyboard(
    players: List[Player], prefix: str, skip: bool = False, role_btn: bool = False
) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for p in players:
        b.button(text=p.name, callback_data=f"{prefix}:{p.user_id}")
    b.adjust(2)
    if skip:
        b.row(InlineKeyboardButton(text="⏭ Hech kimni osmaymiz", callback_data=f"{prefix}:0"))
    if role_btn:
        b.row(InlineKeyboardButton(text="🎭 Mening rolim", callback_data="my_role"))
    return b.as_markup()


def game_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🎭 Mening rolim", callback_data="my_role"),
                InlineKeyboardButton(text="👥 Tirik o'yinchilar", callback_data="alive_list"),
            ]
        ]
    )


def panel_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🎲 Yangi o'yin", callback_data="panel:new"),
                InlineKeyboardButton(text="🛑 To'xtatish", callback_data="panel:stop"),
            ],
            [
                InlineKeyboardButton(text="🎭 Mening rolim", callback_data="my_role"),
                InlineKeyboardButton(text="👥 Tirik o'yinchilar", callback_data="alive_list"),
            ],
        ]
    )


def night_targets(game: Game, p: Player, kind: str) -> List[Player]:
    alive = alive_players(game)
    if kind == "heal":
        return alive
    if kind == "kill":
        return [x for x in alive if not is_mafia_team(x.role)]
    return [x for x in alive if x.user_id != p.user_id]


# ======================= AI =======================
def ai_choose_target(game: Game, bp: Player, kind: str, cands: List[Player]) -> Player:
    diff = game.difficulty.value[1]
    if kind == "kill" and diff >= 4 and random.random() < 0.6:
        special = [p for p in cands if p.role in (Role.DOCTOR, Role.DETECTIVE, Role.BODYGUARD)]
        if special:
            return random.choice(special)
    if kind == "check" and diff >= 2:
        fresh = [p for p in cands if p.user_id not in game.checked and p.user_id not in game.known_mafias]
        if fresh:
            return random.choice(fresh)
    if kind == "heal" and diff >= 3 and random.random() < 0.3:
        return bp
    return random.choice(cands)


def ai_night_actions(game: Game) -> None:
    for bp in [p for p in alive_players(game) if p.is_bot and p.role in ROLE_ACTION]:
        kind, _ = ROLE_ACTION[bp.role]
        cands = night_targets(game, bp, kind)
        if not cands:
            continue
        target = ai_choose_target(game, bp, kind, cands)
        if kind == "check":
            game.checked.add(target.user_id)
        game.night.setdefault(kind, {})[bp.user_id] = target.user_id


def ai_voting(game: Game) -> None:
    alive = alive_players(game)
    diff = game.difficulty.value[1]
    chance = {1: 0.0, 2: 0.4, 3: 0.7, 4: 0.95}[diff]
    known = [p for p in alive if p.user_id in game.known_mafias]
    shared: Optional[Player] = None
    for bp in [p for p in alive if p.is_bot]:
        others = [p for p in alive if p.user_id != bp.user_id]
        if not others:
            continue
        if is_mafia_team(bp.role):
            cands = [p for p in others if not is_mafia_team(p.role)] or others
            if diff >= 3:
                shared = shared or random.choice(cands)
                if shared in cands:
                    game.votes[bp.user_id] = shared.user_id
                    continue
        elif bp.role != Role.MANIAC and known and random.random() < chance:
            game.votes[bp.user_id] = random.choice([k for k in known if k.user_id != bp.user_id] or others).user_id
            continue
        else:
            cands = others
        game.votes[bp.user_id] = random.choice(cands).user_id


# ======================= ASOSIY KOMANDALAR =======================
def main_menu_kb() -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton(text="👤 Profil", callback_data="menu:profile"),
            InlineKeyboardButton(text="🛒 Do'kon", callback_data="menu:shop"),
        ],
        [
            InlineKeyboardButton(text="🏆 Reyting", callback_data="menu:top"),
            InlineKeyboardButton(text="📖 Qo'llanma", callback_data="menu:help"),
        ],
        [InlineKeyboardButton(text="🎭 Mening rolim", callback_data="my_role")],
    ]
    if BOT_USERNAME:
        rows.append(
            [
                InlineKeyboardButton(
                    text="➕ Botni guruhga qo'shish",
                    url=f"https://t.me/{BOT_USERNAME}?startgroup=true&admin=restrict_members",
                )
            ]
        )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def private_kb(chat_id: int) -> Optional[InlineKeyboardMarkup]:
    return main_menu_kb() if chat_id > 0 else None


def help_text() -> str:
    return (
        "📖 <b>Qo'llanma</b>\n\n"
        "<b>Guruhda:</b>\n/newgame: yangi o'yin lobbysi\n/stopgame: o'yinni to'xtatish (host yoki admin)\n"
        "/menu: boshqaruv paneli (tugmalar)\n\n"
        "<b>Shaxsiy chatda:</b>\n/menu: asosiy menyu\n/profile, /shop, /top\n\n"
        "<b>Rollar:</b>\n" + "\n".join(f"{r.value}: {d}" for r, d in ROLE_DESC.items()) + "\n\n"
        "<b>Muhim:</b> o'yinga qo'shilishdan oldin botga shaxsiy chatda /start bosing. "
        "Bot guruhda admin bo'lishi va a'zolarni cheklash huquqiga ega bo'lishi kerak.\n"
        "🎭 <b>Mening rolim</b> tugmasi rolingizni faqat sizga ko'rsatadi."
    )


async def send_help(chat_id: int) -> None:
    await safe_send(chat_id, help_text(), reply_markup=private_kb(chat_id))


async def send_profile(chat_id: int, u) -> None:
    row = get_or_create_user(u.id, u.full_name)
    played, wins = row["games_played"], row["wins"]
    rate = int(wins / played * 100) if played else 0
    await safe_send(
        chat_id,
        f"👤 <b>O'yinchi profili:</b> {esc(u.full_name)}{' ✨VIP' if row['vip'] else ''}\n\n"
        f"🎮 O'yinlar: {played}\n🏆 G'alabalar: {wins} ({rate}%)\n"
        f"💰 Tangalar: {row['coins']} 🪙\n❤️ Jonlar (Revive): {row['revives']} ta",
        reply_markup=private_kb(chat_id),
    )


async def send_top(chat_id: int) -> None:
    rows = conn.execute(
        "SELECT name, wins, games_played FROM users WHERE games_played > 0 "
        "ORDER BY wins DESC, games_played ASC LIMIT 10"
    ).fetchall()
    if not rows:
        await safe_send(chat_id, "Hozircha reyting bo'sh.", reply_markup=private_kb(chat_id))
        return
    medals = ["🥇", "🥈", "🥉"]
    lines = [
        f"{medals[i] if i < 3 else str(i + 1) + '.'} {esc(r['name'])}: {r['wins']} g'alaba / {r['games_played']} o'yin"
        for i, r in enumerate(rows)
    ]
    await safe_send(chat_id, "🏆 <b>Eng yaxshi o'yinchilar</b>\n\n" + "\n".join(lines), reply_markup=private_kb(chat_id))


async def send_shop(chat_id: int) -> None:
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=f"❤️ Jon sotib olish ({REVIVE_PRICE} tanga)", callback_data="buy_revive")],
            [InlineKeyboardButton(text=f"✨ VIP maqom ({VIP_PRICE} tanga)", callback_data="buy_vip")],
        ]
    )
    await safe_send(
        chat_id,
        "🛒 <b>Do'kon</b>\n\n"
        "❤️ <b>Jon:</b> kechasi o'ldirilsangiz, bitta jon sarflanib, tirik qolasiz.\n"
        "✨ <b>VIP:</b> har o'yindan 2 barobar ko'p tanga olasiz.",
        reply_markup=kb,
    )


@router.message(CommandStart(), F.chat.type == ChatType.PRIVATE)
async def cmd_start(message: Message):
    get_or_create_user(message.from_user.id, message.from_user.full_name)
    if is_banned(message.from_user.id):
        await message.answer("Siz bloklangansiz.")
        return
    await message.answer(
        "👋 <b>Mafia o'yin botiga xush kelibsiz!</b>\n\n"
        "Endi siz o'yinga qo'shila olasiz va tungi harakatlar shu yerga keladi.\n"
        "Guruhda <b>/newgame</b> yozing yoki pastdagi tugmalardan foydalaning:",
        reply_markup=main_menu_kb(),
    )


@router.message(Command("menu"))
async def cmd_menu(message: Message):
    if message.chat.type == ChatType.PRIVATE:
        get_or_create_user(message.from_user.id, message.from_user.full_name)
        await message.answer("🎛 <b>Asosiy menyu</b>", reply_markup=main_menu_kb())
    else:
        await message.answer("🎛 <b>O'yin paneli</b>", reply_markup=panel_keyboard())


@router.message(Command("id"))
async def cmd_id(message: Message):
    await message.answer(f"🆔 Sizning Telegram ID raqamingiz: <code>{message.from_user.id}</code>")


@router.message(Command("help"))
async def cmd_help(message: Message):
    await send_help(message.chat.id)


@router.message(Command("profile"))
async def cmd_profile(message: Message):
    await send_profile(message.chat.id, message.from_user)


@router.message(Command("top"))
async def cmd_top(message: Message):
    await send_top(message.chat.id)


@router.message(Command("shop"))
async def cmd_shop(message: Message):
    await send_shop(message.chat.id)


@router.callback_query(F.data.startswith("menu:"))
async def cb_menu(callback: CallbackQuery):
    action = callback.data.split(":")[1]
    chat_id = callback.message.chat.id
    await callback.answer()
    if action == "profile":
        await send_profile(chat_id, callback.from_user)
    elif action == "shop":
        await send_shop(chat_id)
    elif action == "top":
        await send_top(chat_id)
    elif action == "help":
        await send_help(chat_id)


@router.callback_query(F.data == "my_role")
async def cb_my_role(callback: CallbackQuery):
    """Rolni faqat bosgan odamga ko'rsatadi (alert oynasi boshqalarga ko'rinmaydi)."""
    uid = callback.from_user.id
    game = games.get(user_game_map.get(uid, 0))
    if not game:
        await callback.answer("Siz hozir hech qanday o'yinda emassiz.", show_alert=True)
        return
    p = game.players.get(uid)
    if not p or p.role is None:
        await callback.answer("Rollar hali taqsimlanmagan. O'yin boshlanishini kuting.", show_alert=True)
        return
    text = f"{p.role.value}\n{ROLE_DESC[p.role]}"
    if is_mafia_team(p.role):
        team = ", ".join(x.name for x in game.players.values() if is_mafia_team(x.role))
        text += f"\n🤝 Jamoa: {team}"
    if not p.is_alive:
        text += "\n💀 Siz o'ldingiz."
    if len(text) > 200:
        text = text[:197] + "..."
    await callback.answer(text, show_alert=True)


@router.callback_query(F.data == "alive_list")
async def cb_alive_list(callback: CallbackQuery):
    game = games.get(user_game_map.get(callback.from_user.id, 0)) or games.get(callback.message.chat.id)
    if not game or game.phase in (Phase.LOBBY, Phase.STARTING):
        await callback.answer("O'yin hali boshlanmagan.", show_alert=True)
        return
    alive = alive_players(game)
    text = f"🧍 Tirik ({len(alive)}): " + ", ".join(p.name for p in alive)
    if len(text) > 200:
        text = text[:197] + "..."
    await callback.answer(text, show_alert=True)


@router.callback_query(F.data == "buy_revive")
async def cb_buy_revive(callback: CallbackQuery):
    u = callback.from_user
    row = get_or_create_user(u.id, u.full_name)
    if row["coins"] < REVIVE_PRICE:
        await callback.answer(f"Yetarli tangangiz yo'q! (Kerak: {REVIVE_PRICE} 🪙)", show_alert=True)
        return
    conn.execute(
        "UPDATE users SET coins = coins - ?, revives = revives + 1 WHERE user_id = ?", (REVIVE_PRICE, u.id)
    )
    conn.commit()
    await callback.answer("Siz 1 ta jon sotib oldingiz! ❤️", show_alert=True)


@router.callback_query(F.data == "buy_vip")
async def cb_buy_vip(callback: CallbackQuery):
    u = callback.from_user
    row = get_or_create_user(u.id, u.full_name)
    if row["vip"]:
        await callback.answer("Sizda allaqachon VIP bor! ✨", show_alert=True)
        return
    if row["coins"] < VIP_PRICE:
        await callback.answer(f"Yetarli tangangiz yo'q! (Kerak: {VIP_PRICE} 🪙)", show_alert=True)
        return
    conn.execute("UPDATE users SET coins = coins - ?, vip = 1 WHERE user_id = ?", (VIP_PRICE, u.id))
    conn.commit()
    await callback.answer("Tabriklaymiz, siz VIP bo'ldingiz! ✨", show_alert=True)


# ======================= LOBBY =======================
def lobby_keyboard(game: Game) -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton(text="➕ Qo'shilish", callback_data="join_game"),
            InlineKeyboardButton(text="🚪 Chiqish", callback_data="leave_game"),
        ],
        [
            InlineKeyboardButton(text="🤖 +1 Bot", callback_data="add_bot:1"),
            InlineKeyboardButton(text="🤖 +4 Bot", callback_data="add_bot:4"),
            InlineKeyboardButton(text="🗑 Botlarsiz", callback_data="remove_bots"),
        ],
        [InlineKeyboardButton(text=f"⚙️ AI qiyinchiligi: {game.difficulty.value[0]}", callback_data="cycle_diff")],
        [InlineKeyboardButton(text="▶️ O'yinni boshlash", callback_data="start_game")],
    ]
    if BOT_USERNAME:
        rows.append([InlineKeyboardButton(text="🤖 Botni ishga tushirish", url=f"https://t.me/{BOT_USERNAME}?start=play")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def render_lobby_text(game: Game) -> str:
    names = "\n".join(f"{i + 1}. {esc(p.name)}" for i, p in enumerate(game.players.values()))
    if not names:
        names = "Hozircha bo'sh"
    return (
        f"🎲 <b>Mafia lobbysi</b>\n⚙️ Daraja: <b>{game.difficulty.value[0]}</b>\n"
        f"👥 O'yinchilar: {len(game.players)}/{MAX_PLAYERS} (kamida {MIN_PLAYERS})\n\n"
        f"<b>Ro'yxat:</b>\n{names}"
    )


async def refresh_lobby(callback: CallbackQuery, game: Game) -> None:
    await safe_edit(callback.message, render_lobby_text(game), lobby_keyboard(game))


async def open_lobby(chat_id: int, user_id: int) -> None:
    if is_banned(user_id):
        await safe_send(chat_id, "Siz bloklangansiz, o'yin ocha olmaysiz.")
        return
    if chat_id in games:
        await safe_send(chat_id, "Bu guruhda faol o'yin bor! To'xtatish uchun /stopgame yozing.")
        return
    game = Game(chat_id=chat_id, host_id=user_id)
    games[chat_id] = game
    try:
        me = await bot.get_chat_member(chat_id, bot.id)
        if not (me.status == ChatMemberStatus.ADMINISTRATOR and getattr(me, "can_restrict_members", False)):
            await safe_send(
                chat_id,
                "⚠️ Bot guruhda <b>admin</b> bo'lib, <b>a'zolarni cheklash</b> huquqiga ega bo'lmasa, "
                "tunda guruhni jim qila olmaydi.",
            )
    except Exception:
        pass
    await safe_send(chat_id, render_lobby_text(game), reply_markup=lobby_keyboard(game))


@router.message(Command("newgame"))
async def cmd_newgame(message: Message):
    if message.chat.type == ChatType.PRIVATE:
        await message.answer("Bu buyruqni guruhda ishlating!")
        return
    await open_lobby(message.chat.id, message.from_user.id)


@router.callback_query(F.data == "panel:new")
async def cb_panel_new(callback: CallbackQuery):
    if callback.message.chat.type == ChatType.PRIVATE:
        await callback.answer("Buni guruhda ishlating!", show_alert=True)
        return
    await callback.answer()
    await open_lobby(callback.message.chat.id, callback.from_user.id)


@router.callback_query(F.data == "join_game")
async def cb_join_game(callback: CallbackQuery):
    chat_id = callback.message.chat.id
    user = callback.from_user
    game = games.get(chat_id)
    if not game or game.phase != Phase.LOBBY:
        await callback.answer()
        return
    if user.id in game.players:
        await callback.answer("Siz allaqachon qo'shilgansiz!", show_alert=True)
        return
    if is_banned(user.id):
        await callback.answer("Siz bloklangansiz.", show_alert=True)
        return
    if user_game_map.get(user.id, chat_id) != chat_id:
        await callback.answer("Siz boshqa guruhdagi o'yinda ishtirok etyapsiz!", show_alert=True)
        return
    if len(game.players) >= MAX_PLAYERS:
        await callback.answer("Lobby to'lgan!", show_alert=True)
        return
    try:
        await bot.send_chat_action(user.id, "typing")
    except (TelegramForbiddenError, TelegramBadRequest):
        await callback.answer(
            f"Avval @{BOT_USERNAME} ga o'tib /start bosing, keyin qayta qo'shiling!", show_alert=True
        )
        return
    get_or_create_user(user.id, user.full_name)
    game.players[user.id] = Player(user_id=user.id, name=user.full_name)
    user_game_map[user.id] = chat_id
    await callback.answer("Qo'shildingiz!")
    await refresh_lobby(callback, game)


@router.callback_query(F.data == "leave_game")
async def cb_leave_game(callback: CallbackQuery):
    game = games.get(callback.message.chat.id)
    if not game or game.phase != Phase.LOBBY:
        await callback.answer()
        return
    uid = callback.from_user.id
    if uid not in game.players:
        await callback.answer("Siz ro'yxatda yo'qsiz.", show_alert=True)
        return
    game.players.pop(uid)
    user_game_map.pop(uid, None)
    await callback.answer("Chiqdingiz.")
    await refresh_lobby(callback, game)


@router.callback_query(F.data.startswith("add_bot:"))
async def cb_add_bot(callback: CallbackQuery):
    game = games.get(callback.message.chat.id)
    if not game or game.phase != Phase.LOBBY:
        await callback.answer()
        return
    count = int(callback.data.split(":")[1])
    used = {p.name for p in game.players.values()}
    free = [n for n in BOT_NAMES if n not in used]
    added = 0
    for _ in range(count):
        if len(game.players) >= MAX_PLAYERS or not free:
            break
        bid = -random.randint(10000, 99999)
        while bid in game.players:
            bid = -random.randint(10000, 99999)
        game.players[bid] = Player(user_id=bid, name=free.pop(0), is_bot=True)
        added += 1
    if not added:
        await callback.answer("Maksimal o'yinchilar soniga yetildi!", show_alert=True)
        return
    await callback.answer()
    await refresh_lobby(callback, game)


@router.callback_query(F.data == "remove_bots")
async def cb_remove_bots(callback: CallbackQuery):
    game = games.get(callback.message.chat.id)
    if not game or game.phase != Phase.LOBBY:
        await callback.answer()
        return
    for uid in [u for u, p in game.players.items() if p.is_bot]:
        game.players.pop(uid)
    await callback.answer("Botlar olib tashlandi.")
    await refresh_lobby(callback, game)


@router.callback_query(F.data == "cycle_diff")
async def cb_cycle_diff(callback: CallbackQuery):
    game = games.get(callback.message.chat.id)
    if not game or game.phase != Phase.LOBBY:
        await callback.answer()
        return
    order = list(Difficulty)
    game.difficulty = order[(order.index(game.difficulty) + 1) % len(order)]
    await callback.answer()
    await refresh_lobby(callback, game)


@router.callback_query(F.data == "start_game")
async def cb_start_game(callback: CallbackQuery):
    chat_id = callback.message.chat.id
    game = games.get(chat_id)
    if not game or game.phase != Phase.LOBBY:
        await callback.answer()
        return
    uid = callback.from_user.id
    if uid != game.host_id and not await is_chat_admin(chat_id, uid):
        await callback.answer("O'yinni faqat host yoki admin boshlay oladi!", show_alert=True)
        return
    if len(game.players) < MIN_PLAYERS:
        await callback.answer(f"Kamida {MIN_PLAYERS} ta o'yinchi kerak!", show_alert=True)
        return
    if game.phase != Phase.LOBBY:
        await callback.answer()
        return
    game.phase = Phase.STARTING
    await callback.answer()
    assign_roles(game)
    try:
        chat = await bot.get_chat(chat_id)
        game.orig_perms = chat.permissions
    except Exception:
        game.orig_perms = None

    await safe_edit(callback.message, "🎭 <b>Rollar taqsimlandi!</b> O'yin boshlandi.")
    mafia_names = ", ".join(esc(p.name) for p in game.players.values() if is_mafia_team(p.role))
    failed = []
    for p in game.players.values():
        if p.is_bot:
            continue
        extra = f"\n🤝 Mafiya jamoasi: {mafia_names}" if is_mafia_team(p.role) else ""
        ok = await safe_send(
            p.user_id, f"Sizning rolingiz: <b>{p.role.value}</b>\n<i>{ROLE_DESC[p.role]}</i>{extra}"
        )
        if not ok:
            failed.append(esc(p.name))
    if failed:
        await safe_send(
            chat_id,
            f"⚠️ Quyidagilarga rol yuborib bo'lmadi (botga /start bosmagan yoki bloklagan): {', '.join(failed)}",
        )
    counts = Counter(p.role for p in game.players.values())
    comp = "\n".join(f"{r.value}: {n}" for r, n in counts.items())
    await safe_send(
        chat_id,
        f"👥 <b>O'yin tarkibi ({len(game.players)} kishi):</b>\n{comp}\n\n"
        "🎭 Rolingizni unutsangiz, pastdagi tugmani bosing: javob faqat o'zingizga ko'rinadi.",
        reply_markup=game_keyboard(),
    )
    if games.get(chat_id) is not game:
        return
    game.task = asyncio.create_task(run_game(game))


async def request_stop(chat_id: int, user_id: int) -> None:
    game = games.get(chat_id)
    if not game:
        await safe_send(chat_id, "Faol o'yin yo'q.")
        return
    if user_id != game.host_id and not await is_chat_admin(chat_id, user_id):
        await safe_send(chat_id, "O'yinni faqat host yoki admin to'xtata oladi.")
        return
    await safe_send(chat_id, "🛑 O'yin to'xtatildi.")
    if game.task and not game.task.done():
        game.task.cancel()
    else:
        await cleanup_game(game)


@router.message(Command("stopgame"))
async def cmd_stopgame(message: Message):
    await request_stop(message.chat.id, message.from_user.id)


@router.callback_query(F.data == "panel:stop")
async def cb_panel_stop(callback: CallbackQuery):
    if callback.message.chat.type == ChatType.PRIVATE:
        await callback.answer("Buni guruhda ishlating!", show_alert=True)
        return
    await callback.answer()
    await request_stop(callback.message.chat.id, callback.from_user.id)


# ======================= O'YIN SIKLI =======================
async def run_game(game: Game) -> None:
    try:
        while True:
            await night_phase(game)
            if await finish_if_over(game):
                return
            await day_phase(game)
            await voting_phase(game)
            if await finish_if_over(game):
                return
    except asyncio.CancelledError:
        raise
    except Exception:
        log.exception("O'yinda kutilmagan xato")
        await safe_send(game.chat_id, "⚠️ O'yinda xatolik yuz berdi va u to'xtatildi.")
    finally:
        await cleanup_game(game)


async def finish_if_over(game: Game) -> bool:
    winner = check_winner(game)
    if winner is None and game.day_count >= MAX_DAYS:
        winner = Winner.DRAW
    if winner is None:
        return False
    await end_game(game, winner)
    return True


async def night_phase(game: Game) -> None:
    game.phase = Phase.NIGHT
    game.day_count += 1
    game.night = {}
    game.acted = set()
    game.expected = set()
    game.event = asyncio.Event()

    # kechagi shantaj cheklovini olib tashlaymiz (guruh hali ochiq)
    for p in game.players.values():
        if p.silenced:
            p.silenced = False
            if not p.is_bot and p.is_alive:
                await unrestrict_user(game, p.user_id)

    game.perms_changed = True
    await set_group_perms(game.chat_id, MUTED_PERMS)
    await safe_send(game.chat_id, f"🌃 <b>{game.day_count}-tun boshlandi.</b> Guruh tinchidi, harakatlar boshlandi...",
        reply_markup=game_keyboard(),
    )

    for p in alive_players(game):
        if p.is_bot or p.role not in ROLE_ACTION:
            continue
        kind, prompt = ROLE_ACTION[p.role]
        kb = players_keyboard(night_targets(game, p, kind), f"act:{kind}")
        if await safe_send(p.user_id, prompt, reply_markup=kb):
            game.expected.add(p.user_id)
        else:
            await safe_send(game.chat_id, f"⚠️ {esc(p.name)} ga xabar yuborib bo'lmadi (botga /start bosmagan).")

    ai_night_actions(game)

    loop = asyncio.get_running_loop()
    t0 = loop.time()
    if not game.expected:
        game.event.set()
    await wait_event(game.event, NIGHT_SECONDS)
    remaining = NIGHT_MIN_SECONDS - (loop.time() - t0)
    if remaining > 0:
        await asyncio.sleep(remaining)
    await resolve_night(game)


@router.callback_query(F.data.startswith("act:"))
async def cb_night_action(callback: CallbackQuery):
    uid = callback.from_user.id
    game = games.get(user_game_map.get(uid, 0))
    if not game or game.phase != Phase.NIGHT:
        await callback.answer("Hozir tun emas.", show_alert=True)
        return
    p = game.players.get(uid)
    if not p or not p.is_alive or p.role not in ROLE_ACTION:
        await callback.answer()
        return
    _, kind, target = callback.data.split(":")
    if kind != ROLE_ACTION[p.role][0]:
        await callback.answer()
        return
    if uid in game.acted:
        await callback.answer("Siz bu tunda allaqachon tanlagansiz!", show_alert=True)
        return
    target_id = int(target)
    valid = {x.user_id for x in night_targets(game, p, kind)}
    if target_id not in valid:
        await callback.answer("Bu tanlov mumkin emas.", show_alert=True)
        return
    game.night.setdefault(kind, {})[uid] = target_id
    game.acted.add(uid)
    await callback.answer()
    await safe_edit(callback.message, f"🎯 Tanlovingiz qabul qilindi: <b>{esc(game.players[target_id].name)}</b>")
    if game.expected and game.expected <= game.acted:
        game.event.set()


async def resolve_night(game: Game) -> None:
    night = game.night

    def first(kind: str) -> Optional[int]:
        d = night.get(kind)
        return next(iter(d.values())) if d else None

    kill_target = None
    picks = night.get("kill", {})
    if picks:
        don_picks = [u for u in picks if game.players[u].role == Role.DON]
        kill_target = picks[don_picks[0]] if don_picks else random.choice(list(picks.values()))
    maniac_target = first("maniac")
    heal = first("heal")
    guard = first("guard")
    silence = first("silence")
    bodyguard = next((p for p in alive_players(game) if p.role == Role.BODYGUARD), None)

    deaths: List[Player] = []
    notes: List[str] = []
    for t in (kill_target, maniac_target):
        if t is None or t not in game.players or not game.players[t].is_alive:
            continue
        victim = game.players[t]
        if bodyguard and bodyguard.is_alive and guard == t and bodyguard.user_id != t:
            victim = bodyguard
            notes.append("🛡 Tansoqchi hujum oldiga o'zini tashladi!")
        if victim in deaths or not victim.is_alive:
            continue
        if heal == victim.user_id:
            continue
        if not victim.is_bot and use_revive(victim.user_id):
            notes.append(f"❤️ <b>{esc(victim.name)}</b> qo'shimcha jonini sarfladi va tirik qoldi!")
            continue
        deaths.append(victim)

    # Komissar tekshiruvi
    for actor, tgt in night.get("check", {}).items():
        t = game.players[tgt]
        is_mafia = t.role == Role.MAFIA
        if game.players[actor].is_bot:
            if is_mafia:
                game.known_mafias.add(tgt)
        else:
            res = "🤵🏼 Mafia" if is_mafia else "👨🏼 Tinch aholi"
            await safe_send(actor, f"🔍 Tekshiruv natijasi: <b>{esc(t.name)}</b> — {res}")

    # O'g'ri
    for actor, tgt in night.get("steal", {}).items():
        a, t = game.players[actor], game.players[tgt]
        if a.is_bot or t.is_bot:
            continue
        amt = transfer_coins(tgt, actor, STEAL_AMOUNT)
        if amt:
            await safe_send(actor, f"🦹🏼 Siz {esc(t.name)} dan {amt} 🪙 o'g'irladingiz!")
            await safe_send(tgt, f"🦹🏼 Kechasi sizdan {amt} 🪙 o'g'irlandi!")
        else:
            await safe_send(actor, f"🦹🏼 {esc(t.name)} da o'g'irlaydigan tanga yo'q ekan.")

    # o'limlarni qo'llash
    for v in deaths:
        v.is_alive = False
        if not v.is_bot:
            await restrict_user(game.chat_id, v.user_id)

    # Shantajchi
    if silence is not None and silence in game.players and game.players[silence].is_alive:
        s = game.players[silence]
        s.silenced = True
        notes.append(f"🗣 Shantajchi <b>{esc(s.name)}</b> ni jim qildi: u bugun gapira va ovoz bera olmaydi.")
        if not s.is_bot:
            await restrict_user(game.chat_id, s.user_id)
            await safe_send(s.user_id, "🗣 Sizga shantaj qilindi: bugun gapira va ovoz bera olmaysiz.")

    report = [f"🌅 <b>{game.day_count}-kun boshlandi!</b>", ""]
    if deaths:
        for v in deaths:
            report.append(f"💀 <b>{esc(v.name)}</b> kechasi o'ldirildi. Roli: {v.role.value}")
    else:
        report.append("🕊 Tun tinch o'tdi, hech kim o'lmadi.")
    report += notes
    await safe_send(game.chat_id, "\n".join(report))


async def day_phase(game: Game) -> None:
    game.phase = Phase.DAY
    await set_group_perms(game.chat_id, game.orig_perms or FULL_PERMS)
    names = ", ".join(esc(p.name) for p in alive_players(game))
    await safe_send(
        game.chat_id,
        f"🗣 <b>Muhokama vaqti ({DAY_SECONDS} soniya)!</b>\n\n🧍 Tirik o'yinchilar: {names}",
        reply_markup=game_keyboard(),
    )
    await asyncio.sleep(DAY_SECONDS)


async def voting_phase(game: Game) -> None:
    game.phase = Phase.VOTING
    game.votes = {}
    game.event = asyncio.Event()
    alive = alive_players(game)
    game.expected = {p.user_id for p in alive if not p.is_bot and not p.silenced}
    await safe_send(
        game.chat_id,
        f"⚖️ <b>Ovoz berish boshlandi!</b> ({VOTE_SECONDS} soniya) Kimni osamiz?",
        reply_markup=players_keyboard(alive, "vote", skip=True, role_btn=True),
    )
    ai_voting(game)

    loop = asyncio.get_running_loop()
    t0 = loop.time()
    if not game.expected:
        game.event.set()
    await wait_event(game.event, VOTE_SECONDS)
    remaining = VOTE_MIN_SECONDS - (loop.time() - t0)
    if remaining > 0:
        await asyncio.sleep(remaining)
    await process_voting(game)


@router.callback_query(F.data.startswith("vote:"))
async def cb_vote(callback: CallbackQuery):
    voter_id = callback.from_user.id
    game = games.get(user_game_map.get(voter_id, 0))
    if not game or game.phase != Phase.VOTING or callback.message.chat.id != game.chat_id:
        await callback.answer("Ovoz berish hozir yopiq.", show_alert=True)
        return
    p = game.players.get(voter_id)
    if not p or not p.is_alive:
        await callback.answer("Siz ovoz bera olmaysiz.", show_alert=True)
        return
    if p.silenced:
        await callback.answer("Sizga shantaj qilingan, ovoz bera olmaysiz!", show_alert=True)
        return
    target = int(callback.data.split(":")[1])
    if target == voter_id:
        await callback.answer("O'zingizga ovoz bera olmaysiz!", show_alert=True)
        return
    if target != 0 and not (target in game.players and game.players[target].is_alive):
        await callback.answer("Bu o'yinchi tirik emas.", show_alert=True)
        return
    game.votes[voter_id] = target
    await callback.answer("Ovozingiz qabul qilindi!")
    if game.expected and game.expected <= set(game.votes):
        game.event.set()


async def process_voting(game: Game) -> None:
    if not game.votes:
        await safe_send(game.chat_id, "🤷‍♂️ Hech kim ovoz bermadi.")
        return

    counts: Dict[int, int] = {}
    voters: Dict[int, List[str]] = {}
    for voter, tgt in game.votes.items():
        counts[tgt] = counts.get(tgt, 0) + 1
        voters.setdefault(tgt, []).append(esc(game.players[voter].name))

    lines = []
    for tgt, n in sorted(counts.items(), key=lambda x: -x[1]):
        label = "⏭ Hech kim" if tgt == 0 else esc(game.players[tgt].name)
        lines.append(f"• {label}: {n} ovoz ← {', '.join(voters[tgt])}")
    await safe_send(game.chat_id, "📊 <b>Ovoz berish natijasi:</b>\n" + "\n".join(lines))

    top = max(counts.values())
    leaders = [t for t, c in counts.items() if c == top]
    if len(leaders) > 1:
        await safe_send(game.chat_id, "⚖️ Ovozlar teng keldi, hech kim osilmadi.")
        return
    if leaders[0] == 0:
        await safe_send(game.chat_id, "🕊 Shahar hech kimni osmaslikka qaror qildi.")
        return
    executed = game.players[leaders[0]]
    executed.is_alive = False
    await safe_send(game.chat_id, f"🔨 <b>{esc(executed.name)}</b> osildi! Roli: {executed.role.value}")
    if not executed.is_bot:
        await restrict_user(game.chat_id, executed.user_id)


# ======================= YAKUNLASH =======================
async def end_game(game: Game, winner: Winner) -> None:
    def player_won(p: Player) -> bool:
        if winner == Winner.TOWN:
            return p.role not in (Role.MAFIA, Role.DON, Role.MANIAC)
        if winner == Winner.MAFIA:
            return is_mafia_team(p.role)
        if winner == Winner.MANIAC:
            return p.role == Role.MANIAC
        return False

    table = "\n".join(
        f"{'✅' if p.is_alive else '💀'} {esc(p.name)}: {p.role.value}" for p in game.players.values()
    )
    await safe_send(game.chat_id, f"{WINNER_TEXT[winner]}\n\n<b>Rollar:</b>\n{table}\n\nO'yin yakunlandi!")
    humans = sum(1 for p in game.players.values() if not p.is_bot)
    conn.execute(
        "INSERT INTO games_log (chat_id, winner, players, humans) VALUES (?, ?, ?, ?)",
        (game.chat_id, winner.value, len(game.players), humans),
    )
    conn.commit()
    for p in game.players.values():
        if p.is_bot:
            continue
        won = player_won(p)
        gain = update_stats(p.user_id, won)
        await safe_send(p.user_id, f"{'🏆 Siz g‘alaba qozondingiz!' if won else 'O‘yin tugadi.'} +{gain} 🪙")


async def cleanup_game(game: Game) -> None:
    if games.get(game.chat_id) is game:
        games.pop(game.chat_id, None)
    for uid in list(game.players):
        if user_game_map.get(uid) == game.chat_id:
            user_game_map.pop(uid, None)
    if game.perms_changed:
        game.perms_changed = False
        await set_group_perms(game.chat_id, game.orig_perms or FULL_PERMS)
        for p in game.players.values():
            if not p.is_bot and (not p.is_alive or p.silenced):
                await unrestrict_user(game, p.user_id)


# ======================= FOYDALANUVCHILARNI ESLAB QOLISH =======================
def remember_user(u) -> None:
    conn.execute("INSERT OR IGNORE INTO users (user_id, name) VALUES (?, ?)", (u.id, u.full_name))
    conn.execute("UPDATE users SET name = ?, username = ? WHERE user_id = ?", (u.full_name, u.username, u.id))
    conn.commit()


class RememberUserMiddleware(BaseMiddleware):
    async def __call__(self, handler, event, data):
        u = getattr(event, "from_user", None)
        if u is not None and not u.is_bot:
            try:
                remember_user(u)
            except Exception:
                log.exception("remember_user xatosi")
        return await handler(event, data)


dp.message.outer_middleware(RememberUserMiddleware())
dp.callback_query.outer_middleware(RememberUserMiddleware())


# ======================= ADMIN =======================
admin_router = Router()
admin_router.message.filter(F.from_user.id.in_(ADMIN_IDS), F.chat.type == ChatType.PRIVATE)
admin_router.callback_query.filter(F.from_user.id.in_(ADMIN_IDS))
dp.include_router(admin_router)
pending_broadcast: Dict[int, str] = {}

ADMIN_HELP = (
    "🛠 <b>Admin paneli</b>\n\n"
    "O'yinchini <b>ID</b>, <b>@username</b> yoki <b>Telegram profil nomi</b> bilan ko'rsatishingiz mumkin.\n\n"
    "/stats: umumiy statistika\n"
    "/find [ism yoki @username]: o'yinchini qidirish (ID sini ko'rsatadi)\n"
    "/user [kim]: o'yinchi ma'lumoti\n"
    "/givecoins [kim] [son]: tanga berish (manfiy son ayiradi)\n"
    "/givelife [kim] [son]: jon berish (son bo'lmasa 1 ta)\n"
    "/broadcast [matn]: barcha o'yinchilarga e'lon\n"
    "/ban [kim]: bloklash\n"
    "/unban [kim]: blokdan chiqarish\n\n"
    "Misollar:\n"
    "/givecoins @ali_01 50\n"
    "/givecoins Ali Valiyev 50\n"
    "/ban 123456789\n\n"
    "Ism bir nechta odamga mos kelsa, bot ro'yxat ko'rsatadi, shunda ID yoki @username ishlating."
)

INT_RE = re.compile(r"-?\d+")


def adm_args(message: Message) -> List[str]:
    return (message.text or "").split()[1:]


def adm_user(uid: int):
    return conn.execute("SELECT * FROM users WHERE user_id = ?", (uid,)).fetchone()


def stats_text() -> str:
    def q(sql: str) -> int:
        return conn.execute(sql).fetchone()[0] or 0

    in_play = sum(1 for g in games.values() for p in g.players.values() if not p.is_bot)
    g_day = q("SELECT COUNT(*) FROM games_log WHERE finished_at >= datetime('now', '-1 day')")
    g_week = q("SELECT COUNT(*) FROM games_log WHERE finished_at >= datetime('now', '-7 day')")
    return (
        "📊 <b>Umumiy statistika</b>\n\n"
        f"👥 Foydalanuvchilar: {q('SELECT COUNT(*) FROM users')}\n"
        f"🎮 Kamida 1 o'yin o'ynaganlar: {q('SELECT COUNT(*) FROM users WHERE games_played > 0')}\n"
        f"✨ VIP: {q('SELECT COUNT(*) FROM users WHERE vip = 1')}\n"
        f"🚫 Bloklangan: {q('SELECT COUNT(*) FROM users WHERE banned = 1')}\n"
        f"💰 Jami tangalar: {q('SELECT SUM(coins) FROM users')}\n"
        f"❤️ Jami jonlar: {q('SELECT SUM(revives) FROM users')}\n\n"
        f"🏁 Tugagan o'yinlar: {q('SELECT COUNT(*) FROM games_log')}\n"
        f"   • oxirgi 24 soat: {g_day}\n"
        f"   • oxirgi 7 kun: {g_week}\n"
        f"💬 O'yin o'ynalgan guruhlar: {q('SELECT COUNT(DISTINCT chat_id) FROM games_log')}\n\n"
        f"▶️ Hozir faol o'yinlar: {len(games)} (ishtirokchi odamlar: {in_play})\n"
        "<i>O'yinlar soni statistika yoqilgan paytdan boshlab hisoblanadi.</i>"
    )


@admin_router.message(Command("admin"))
async def adm_panel(message: Message):
    kb = InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="📊 Statistika", callback_data="adm:stats")]]
    )
    await message.answer(ADMIN_HELP, reply_markup=kb)


@admin_router.callback_query(F.data == "adm:stats")
async def adm_stats_cb(callback: CallbackQuery):
    await callback.answer()
    await safe_send(callback.message.chat.id, stats_text())


@admin_router.message(Command("stats"))
async def adm_stats(message: Message):
    await message.answer(stats_text())


def find_users(query: str) -> List[sqlite3.Row]:
    raw = query.strip()
    if not raw:
        return []
    if raw.isdigit():
        row = adm_user(int(raw))
        return [row] if row else []
    rows = conn.execute("SELECT * FROM users").fetchall()
    key = raw.lstrip("@").casefold()
    if raw.startswith("@"):
        return [r for r in rows if (r["username"] or "").casefold() == key]
    exact = [r for r in rows if (r["name"] or "").casefold() == key or (r["username"] or "").casefold() == key]
    if exact:
        return exact
    return [r for r in rows if key in (r["name"] or "").casefold() or key in (r["username"] or "").casefold()]


def describe_user(r) -> str:
    uname = f" @{esc(r['username'])}" if r["username"] else ""
    return f"{esc(r['name'])}{uname} | <code>{r['user_id']}</code>"


async def resolve_target(message: Message, query: str, create_if_id: bool = False):
    query = query.strip()
    rows = find_users(query)
    if not rows and create_if_id and query.isdigit():
        conn.execute("INSERT OR IGNORE INTO users (user_id, name) VALUES (?, ?)", (int(query), "?"))
        conn.commit()
        rows = find_users(query)
    if not rows:
        await message.answer(
            "❌ O'yinchi topilmadi. U botga kamida bir marta /start bosgan yoki tugma/buyruq ishlatgan bo'lishi kerak. "
            "Qidirish uchun /find [ism] ni sinab ko'ring."
        )
        return None
    if len(rows) > 1:
        lst = "\n".join(f"• {describe_user(r)}" for r in rows[:8])
        more = f"\n... va yana {len(rows) - 8} ta" if len(rows) > 8 else ""
        await message.answer(
            f"⚠️ {len(rows)} ta o'yinchi topildi:\n{lst}{more}\n\nAniq bo'lishi uchun ID yoki @username yozing."
        )
        return None
    return rows[0]


@admin_router.message(Command("find"))
async def adm_find(message: Message):
    q = " ".join(adm_args(message))
    if not q:
        await message.answer("Foydalanish: /find [ism yoki @username]")
        return
    rows = find_users(q)
    if not rows:
        await message.answer("Hech kim topilmadi.")
        return
    lst = "\n".join(f"• {describe_user(r)}" for r in rows[:10])
    more = f"\n... va yana {len(rows) - 10} ta" if len(rows) > 10 else ""
    await message.answer(f"🔎 Topilganlar ({len(rows)}):\n{lst}{more}")


@admin_router.message(Command("user"))
async def adm_user_info(message: Message):
    args = adm_args(message)
    if not args:
        await message.answer("Foydalanish: /user [id yoki @username yoki ism]")
        return
    row = await resolve_target(message, " ".join(args))
    if not row:
        return
    await message.answer(
        f"👤 <b>{esc(row['name'])}</b>{' @' + esc(row['username']) if row['username'] else ''} (<code>{row['user_id']}</code>)\n"
        f"🎮 O'yinlar: {row['games_played']} | 🏆 G'alabalar: {row['wins']}\n"
        f"💰 Tangalar: {row['coins']} | ❤️ Jonlar: {row['revives']}\n"
        f"✨ VIP: {'ha' if row['vip'] else 'yo`q'} | 🚫 Bloklangan: {'ha' if row['banned'] else 'yo`q'}"
    )


@admin_router.message(Command("givecoins"))
async def adm_givecoins(message: Message):
    args = adm_args(message)
    if len(args) < 2 or not INT_RE.fullmatch(args[-1]):
        await message.answer("Foydalanish: /givecoins [id yoki @username yoki ism] [son]")
        return
    amt = int(args[-1])
    row = await resolve_target(message, " ".join(args[:-1]))
    if not row:
        return
    uid = row["user_id"]
    conn.execute("UPDATE users SET coins = MAX(0, coins + ?) WHERE user_id = ?", (amt, uid))
    conn.commit()
    row = adm_user(uid)
    await message.answer(f"✅ {describe_user(row)}\nTangalar o'zgardi ({amt:+d}). Yangi balans: {row['coins']} 🪙")
    if amt > 0:
        await safe_send(uid, f"🎁 Admin sizga {amt} 🪙 berdi!")


@admin_router.message(Command("givelife"))
async def adm_givelife(message: Message):
    args = adm_args(message)
    if not args:
        await message.answer("Foydalanish: /givelife [id yoki @username yoki ism] [son]")
        return
    if len(args) >= 2 and INT_RE.fullmatch(args[-1]):
        amt, target = int(args[-1]), " ".join(args[:-1])
    else:
        amt, target = 1, " ".join(args)
    row = await resolve_target(message, target)
    if not row:
        return
    uid = row["user_id"]
    conn.execute("UPDATE users SET revives = MAX(0, revives + ?) WHERE user_id = ?", (amt, uid))
    conn.commit()
    row = adm_user(uid)
    await message.answer(f"✅ {describe_user(row)}\nJonlar o'zgardi ({amt:+d}). Yangi son: {row['revives']} ❤️")
    if amt > 0:
        await safe_send(uid, f"🎁 Admin sizga {amt} ta jon ❤️ berdi!")


async def adm_set_ban(message: Message, ban: bool) -> None:
    args = adm_args(message)
    cmd = "/ban" if ban else "/unban"
    if not args:
        await message.answer(f"Foydalanish: {cmd} [id yoki @username yoki ism]")
        return
    row = await resolve_target(message, " ".join(args), create_if_id=True)
    if not row:
        return
    uid = row["user_id"]
    if uid in ADMIN_IDS:
        await message.answer("Adminni bloklab bo'lmaydi.")
        return
    conn.execute("UPDATE users SET banned = ? WHERE user_id = ?", (1 if ban else 0, uid))
    conn.commit()
    if ban:
        g = games.get(user_game_map.get(uid, 0))
        if g and g.phase == Phase.LOBBY and uid in g.players:
            g.players.pop(uid)
            user_game_map.pop(uid, None)
        await message.answer(f"🚫 {describe_user(row)}\nBloklandi. U endi o'yin ocha olmaydi va qo'shila olmaydi.")
        await safe_send(uid, "🚫 Siz botdan bloklandingiz.")
    else:
        await message.answer(f"✅ {describe_user(row)}\nBlokdan chiqarildi.")
        await safe_send(uid, "✅ Siz blokdan chiqarildingiz.")


@admin_router.message(Command("ban"))
async def adm_ban(message: Message):
    await adm_set_ban(message, True)


@admin_router.message(Command("unban"))
async def adm_unban(message: Message):
    await adm_set_ban(message, False)


@admin_router.message(Command("broadcast"))
async def adm_broadcast(message: Message):
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip():
        await message.answer("Foydalanish: /broadcast [matn]")
        return
    text = parts[1].strip()
    total = conn.execute("SELECT COUNT(*) FROM users WHERE banned = 0").fetchone()[0]
    pending_broadcast[message.from_user.id] = text
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Yuborish", callback_data="bc:yes"),
                InlineKeyboardButton(text="❌ Bekor qilish", callback_data="bc:no"),
            ]
        ]
    )
    await safe_send(message.chat.id, "📣 <b>E'lon ko'rinishi:</b>", reply_markup=None)
    await safe_send(message.chat.id, text, parse_mode=None)
    await safe_send(message.chat.id, f"Bu xabar <b>{total}</b> ta foydalanuvchiga yuboriladi. Tasdiqlaysizmi?", reply_markup=kb)


@admin_router.callback_query(F.data.in_({"bc:yes", "bc:no"}))
async def adm_broadcast_confirm(callback: CallbackQuery):
    admin_id = callback.from_user.id
    text = pending_broadcast.pop(admin_id, None)
    if text is None:
        await callback.answer("Yuboriladigan e'lon topilmadi.", show_alert=True)
        return
    if callback.data == "bc:no":
        await callback.answer()
        await safe_edit(callback.message, "❌ E'lon bekor qilindi.")
        return
    await callback.answer()
    await safe_edit(callback.message, "⏳ Yuborilmoqda...")
    ids = [r["user_id"] for r in conn.execute("SELECT user_id FROM users WHERE banned = 0")]
    ok = failed = 0
    for uid in ids:
        if await safe_send(uid, text, parse_mode=None):
            ok += 1
        else:
            failed += 1
        await asyncio.sleep(0.05)
    await safe_send(admin_id, f"✅ E'lon yuborildi.\nYetkazildi: {ok}\nYetkazilmadi: {failed} (botni bloklagan yoki /start bosmagan)")


# ======================= ISHGA TUSHIRISH =======================
async def main() -> None:
    global BOT_USERNAME
    me = await bot.get_me()
    BOT_USERNAME = me.username or ""
    await bot.set_my_commands(
        [
            BotCommand(command="menu", description="Tugmalar menyusi"),
            BotCommand(command="id", description="Telegram ID raqamim"),
            BotCommand(command="newgame", description="Yangi o'yin (guruhda)"),
            BotCommand(command="stopgame", description="O'yinni to'xtatish"),
            BotCommand(command="profile", description="Profilim"),
            BotCommand(command="shop", description="Do'kon"),
            BotCommand(command="top", description="Reyting"),
            BotCommand(command="help", description="Qo'llanma"),
        ]
    )
    await bot.delete_webhook(drop_pending_updates=True)
    log.info("Bot @%s ishga tushdi. Adminlar: %s", BOT_USERNAME, sorted(ADMIN_IDS) or "yo'q (ADMIN_ID sozlanmagan)")
    try:
        await dp.start_polling(bot)
    finally:
        tasks = [g.task for g in list(games.values()) if g.task and not g.task.done()]
        for t in tasks:
            t.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
