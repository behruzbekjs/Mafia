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
import json
import logging
import os
import random
import re
import tempfile
import time
import traceback
import sqlite3
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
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
    ErrorEvent,
    FSInputFile,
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
DAY_SECONDS = 30
VOTE_SECONDS = 15
VOTE_MIN_SECONDS = 5
MAX_DAYS = 20

REVIVE_PRICE = 50
VIP_PRICE = 200
WIN_COINS = 50
LOSE_COINS = 10
STEAL_AMOUNT = 20

# kalit: (nomi, narxi, tavsifi)
SHOP_ITEMS = {
    "dvote": ("🗳 Ikki ovoz", 80, "Ovoz berishda 🗳 tugmasini bosing: ovozingiz 2 ta bo'lib sanaladi (bir marta)."),
    "rope": ("🪢 Arqon", 100, "Osishga hukm qilinsangiz, bir marta tirik qolasiz."),
    "nosilence": ("🤐 Shantaj himoyasi", 60, "Shantajchi sizni jim qila olmaydi (bir marta)."),
    "boost": ("💰 Tanga boosteri", 70, "Keyingi o'yindan 2 barobar ko'p tanga olasiz (VIP bilan 3 barobar)."),
    "witness": ("🔍 Ishonch guvohi", 90, "O'yin boshida bitta ishonchli o'yinchini aytadi (faqat tinch aholi rollari uchun)."),
    "ticket": ("🎭 Rol chiptasi", 120, "Lobbyda 🎭 tugmasi orqali rol tanlaysiz (Doktor, Komissar va hokazo). Sizga mafiya yoki manyak roli tushsa, chipta saqlanadi."),
}

# doimiy belgilar: kalit: (emoji, nomi, narxi)
BADGES = {
    "crown": ("👑", "Toj", 150),
    "fire": ("🔥", "Olov", 100),
    "wolf": ("🐺", "Bo'ri", 100),
}

# kunlik bonus
BONUS_COOLDOWN = 24 * 3600
BONUS_STREAK_WINDOW = 48 * 3600
BONUS_BASE = 20
BONUS_STEP = 10
BONUS_MAX_STREAK = 5

# yutuqlar: kalit: (nomi, tavsifi, mukofot)
ACHIEVEMENTS = {
    "first_win": ("🏅 Birinchi g'alaba", "Birinchi marta g'alaba qozoning", 30),
    "games_10": ("🎮 Tajribali", "10 ta o'yin o'ynang", 20),
    "games_50": ("🎖 Veteran", "50 ta o'yin o'ynang", 100),
    "wins_10": ("🏆 G'olib", "10 ta g'alaba qozoning", 100),
    "mafia_win": ("🤵 Mafiya g'alabasi", "Mafiya jamoasida g'alaba qozoning", 40),
    "maniac_win": ("🔪 Yolg'iz bo'ri", "Manyak bo'lib g'alaba qozoning", 60),
    "doctor_win": ("👨🏼‍⚕️ Shifokor", "Doktor bo'lib g'alaba qozoning", 40),
    "detective_win": ("🕵🏼‍♂️ Izquvar", "Komissar bo'lib g'alaba qozoning", 40),
    "rich": ("💰 Boy", "1000 tangaga yeting", 50),
    "streak7": ("🔥 Sodiq", "Kunlik bonusni 7 kun ketma-ket oling", 70),
}

# o'yinni qayta ishga tushganda tiklash: shu vaqtdan eski o'yin yopiladi
RESUME_MAX_AGE = 2 * 3600

AFK_LIMIT = 2              # ketma-ket shuncha marta harakat qilmasa, chetlatiladi
LOBBY_TIMEOUT = 600        # lobby shuncha soniyadan keyin yopiladi
LASTWORD_SECONDS = 8
JUDGE_SECONDS = 8
REF_BONUS = 50
GIFT_MIN, GIFT_MAX = 10, 500
WEEKLY_REWARDS = (300, 200, 100)

CARDS_DIR = Path(__file__).with_name("cards")

bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher()
router = Router()
dp.include_router(router)
BOT_USERNAME = ""
SHUTTING_DOWN = False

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
    return html.escape(text or "", quote=False)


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
if "last_bonus" not in _cols:
    conn.execute("ALTER TABLE users ADD COLUMN last_bonus INTEGER DEFAULT 0")
if "bonus_streak" not in _cols:
    conn.execute("ALTER TABLE users ADD COLUMN bonus_streak INTEGER DEFAULT 0")
if "badge" not in _cols:
    conn.execute("ALTER TABLE users ADD COLUMN badge TEXT DEFAULT ''")
if "joined_at" not in _cols:
    conn.execute("ALTER TABLE users ADD COLUMN joined_at INTEGER DEFAULT 0")
if "referred_by" not in _cols:
    conn.execute("ALTER TABLE users ADD COLUMN referred_by INTEGER")
if "ref_count" not in _cols:
    conn.execute("ALTER TABLE users ADD COLUMN ref_count INTEGER DEFAULT 0")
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
conn.execute(
    """
CREATE TABLE IF NOT EXISTS inventory (
    user_id INTEGER,
    item TEXT,
    qty INTEGER DEFAULT 0,
    PRIMARY KEY (user_id, item)
)
"""
)
conn.execute(
    """
CREATE TABLE IF NOT EXISTS achievements (
    user_id INTEGER,
    ach_key TEXT,
    unlocked_at TEXT DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id, ach_key)
)
"""
)
conn.execute(
    """
CREATE TABLE IF NOT EXISTS active_games (
    chat_id INTEGER PRIMARY KEY,
    data TEXT,
    updated_at INTEGER
)
"""
)
conn.execute(
    """
CREATE TABLE IF NOT EXISTS chat_stats (
    chat_id INTEGER,
    user_id INTEGER,
    wins INTEGER DEFAULT 0,
    games INTEGER DEFAULT 0,
    PRIMARY KEY (chat_id, user_id)
)
"""
)
conn.execute(
    """
CREATE TABLE IF NOT EXISTS weekly_stats (
    week TEXT,
    user_id INTEGER,
    wins INTEGER DEFAULT 0,
    games INTEGER DEFAULT 0,
    PRIMARY KEY (week, user_id)
)
"""
)
conn.execute("CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT)")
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
    if use_item(user_id, "boost"):
        gain += WIN_COINS if won else LOSE_COINS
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


def item_count(user_id: int, item: str) -> int:
    row = conn.execute("SELECT qty FROM inventory WHERE user_id = ? AND item = ?", (user_id, item)).fetchone()
    return row["qty"] if row else 0


def add_item(user_id: int, item: str, n: int = 1) -> None:
    conn.execute("INSERT OR IGNORE INTO inventory (user_id, item, qty) VALUES (?, ?, 0)", (user_id, item))
    conn.execute("UPDATE inventory SET qty = qty + ? WHERE user_id = ? AND item = ?", (n, user_id, item))
    conn.commit()


def use_item(user_id: int, item: str) -> bool:
    cur = conn.execute(
        "UPDATE inventory SET qty = qty - 1 WHERE user_id = ? AND item = ? AND qty > 0", (user_id, item)
    )
    conn.commit()
    return cur.rowcount > 0


def inventory_text(user_id: int) -> str:
    parts = []
    for key, (name, _, _) in SHOP_ITEMS.items():
        n = item_count(user_id, key)
        if n > 0:
            parts.append(f"{name} x{n}")
    return ("\n🎒 Buyumlar: " + ", ".join(parts)) if parts else ""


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
    JUDGE = "⚖️ Sudya"
    JOURNALIST = "📰 Jurnalist"
    ADVOCATE = "💼 Advokat"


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
    Role.JUDGE: "Osishga hukm qilingan odam uchun hukmni bir marta to'xtata olasiz.",
    Role.JOURNALIST: "Har tun ikki kishini tanlaysiz: ular bir jamoadami yoki yo'qligini bilasiz.",
    Role.ADVOCATE: "Mafiya jamoasidasiz. Har tun bir kishini himoya qilasiz: Komissar uni tinch aholi deb ko'radi.",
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
    TRIAL = "trial"


class Mode(Enum):
    STANDARD = ("🎯 Standart", 1.0)
    CLASSIC = ("🎩 Klassik", 1.0)
    CHAOS = ("🌀 Kaos", 1.0)
    FAST = ("⚡ Tez", 0.5)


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
    Role.JOURNALIST: ("report", "📰 Birinchi o'yinchini tanlang:"),
    Role.ADVOCATE: ("defend", "💼 Kimni himoya qilasiz? (Komissar tekshirsa, tinch ko'rinadi)"),
}


@dataclass
class Player:
    user_id: int
    name: str
    role: Optional[Role] = None
    is_alive: bool = True
    is_bot: bool = False
    silenced: bool = False
    afk: int = 0
    power_used: bool = False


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
    double_votes: Set[int] = field(default_factory=set)
    trial_stage: str = ""
    trial_accused: Optional[int] = None
    trial_text: Optional[str] = None
    trial_voters: Set[int] = field(default_factory=set)
    trial_decided: Set[int] = field(default_factory=set)
    trial_cancel: Set[int] = field(default_factory=set)
    trial_weights: Dict[int, int] = field(default_factory=dict)
    trial_total: int = 0
    trial_msg_id: Optional[int] = None
    role_requests: Dict[int, Role] = field(default_factory=dict)
    mode: Mode = Mode.STANDARD
    lovers: List[int] = field(default_factory=list)
    history: List[str] = field(default_factory=list)
    report_first: Dict[int, int] = field(default_factory=dict)
    lw_events: Dict[int, asyncio.Event] = field(default_factory=dict)
    lw_text: Dict[int, str] = field(default_factory=dict)
    judge_pending: Optional[int] = None
    judge_decision: Optional[str] = None

    @property
    def speed(self) -> float:
        return self.mode.value[1]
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
    return role in (Role.MAFIA, Role.DON, Role.ADVOCATE)


def build_roles(mode: Mode, count: int) -> List[Role]:
    roles = [Role.DON, Role.DOCTOR, Role.DETECTIVE]
    if mode == Mode.CLASSIC:
        if count >= 7:
            roles.append(Role.MAFIA)
    elif mode == Mode.CHAOS:
        pool = [
            Role.BODYGUARD, Role.MANIAC, Role.MAFIA, Role.BLACKMAILER,
            Role.THIEF, Role.ADVOCATE, Role.JOURNALIST, Role.JUDGE,
        ]
        random.shuffle(pool)
        roles += pool[: max(0, count - 3)]
        limit = max(1, (count - 1) // 3)
        mafia_n = sum(1 for r in roles if is_mafia_team(r))
        for i, r in enumerate(roles):
            if mafia_n > limit and r in (Role.MAFIA, Role.ADVOCATE):
                roles[i] = Role.CITIZEN
                mafia_n -= 1
    else:
        extras = [
            (5, Role.BODYGUARD), (6, Role.MANIAC), (7, Role.MAFIA), (8, Role.BLACKMAILER),
            (9, Role.THIEF), (10, Role.MAFIA), (11, Role.JOURNALIST), (12, Role.JUDGE),
        ]
        for need, role in extras:
            if count >= need:
                roles.append(role)
    while len(roles) < count:
        roles.append(Role.CITIZEN)
    return roles[:count]


def assign_roles(game: Game) -> None:
    players = list(game.players.values())
    random.shuffle(players)
    roles = build_roles(game.mode, len(players))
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
    if prefix == "vote":
        b.row(InlineKeyboardButton(text="🗳 Ikki ovoz (x2)", callback_data="vote2"))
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
    if kind in ("heal", "defend"):
        return alive
    if kind == "kill":
        return [x for x in alive if not is_mafia_team(x.role)]
    return [x for x in alive if x.user_id != p.user_id]


# ======================= AI =======================
def ai_choose_target(game: Game, bp: Player, kind: str, cands: List[Player]) -> Player:
    diff = game.difficulty.value[1]
    if kind == "defend":
        mates = [p for p in cands if is_mafia_team(p.role)]
        return random.choice(mates or cands)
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
        [
            InlineKeyboardButton(text="🎁 Kunlik bonus", callback_data="menu:bonus"),
            InlineKeyboardButton(text="🏆 Yutuqlar", callback_data="menu:ach"),
        ],
        [
            InlineKeyboardButton(text="🏅 Belgilar", callback_data="menu:badge"),
            InlineKeyboardButton(text="👥 Do'st taklif qilish", callback_data="menu:ref"),
        ],
        [InlineKeyboardButton(text="📅 Haftalik reyting", callback_data="menu:weekly")],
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
        "<b>Shaxsiy chatda:</b>\n/menu: asosiy menyu\n/profile, /shop, /top\n/bonus: kunlik bonus\n/badge: belgilar\n/achievements: yutuqlar\n/weekly: haftalik reyting\n/grouptop: guruh reytingi\n/gift: sovg\'a yuborish (/gift @user 50 yoki /gift @user rope)\n/ref: do\'st taklif qilish\n\n"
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
        f"👤 <b>O'yinchi profili:</b> {esc(row['badge'] + ' ') if row['badge'] else ''}{esc(u.full_name)}{' ✨VIP' if row['vip'] else ''}\n\n"
        f"🎮 O'yinlar: {played}\n🏆 G'alabalar: {wins} ({rate}%)\n"
        f"💰 Tangalar: {row['coins']} 🪙\n❤️ Jonlar (Revive): {row['revives']} ta{inventory_text(u.id)}{achievement_summary(u.id)}",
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
    b = InlineKeyboardBuilder()
    b.button(text=f"❤️ Jon ({REVIVE_PRICE})", callback_data="buy_revive")
    b.button(text=f"✨ VIP ({VIP_PRICE})", callback_data="buy_vip")
    for key, (name, price, _) in SHOP_ITEMS.items():
        b.button(text=f"{name} ({price})", callback_data=f"buy:{key}")
    b.adjust(2)
    bb = InlineKeyboardBuilder()
    for key, (emoji, name, price) in BADGES.items():
        bb.button(text=f"{emoji} {name} ({price})", callback_data=f"badge:{key}")
    bb.adjust(3)
    kb = InlineKeyboardMarkup(inline_keyboard=b.as_markup().inline_keyboard + bb.as_markup().inline_keyboard)
    lines = [
        f"❤️ <b>Jon</b> ({REVIVE_PRICE} 🪙): kechasi o'ldirilsangiz, tirik qolasiz.",
        f"✨ <b>VIP</b> ({VIP_PRICE} 🪙): har o'yindan 2 barobar ko'p tanga.",
    ]
    for name, price, desc in SHOP_ITEMS.values():
        lines.append(f"{name} ({price} 🪙): {desc}")
    badges = ", ".join(f"{e} {n} ({pr} 🪙)" for e, n, pr in BADGES.values())
    lines.append(f"🏅 <b>Belgilar</b> (doimiy, o'yinda ismingiz yonida ko'rinadi): {badges}")
    await safe_send(chat_id, "🛒 <b>Do'kon</b>\n\n" + "\n\n".join(lines), reply_markup=kb)


@router.message(CommandStart(), F.chat.type == ChatType.PRIVATE)
async def cmd_start(message: Message):
    get_or_create_user(message.from_user.id, message.from_user.full_name)
    if is_banned(message.from_user.id):
        await message.answer("Siz bloklangansiz.")
        return
    await process_referral(message)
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
    elif action == "bonus":
        await safe_send(chat_id, claim_bonus(callback.from_user.id, callback.from_user.full_name), reply_markup=private_kb(chat_id))
    elif action == "ach":
        await safe_send(chat_id, achievements_text(callback.from_user.id), reply_markup=private_kb(chat_id))
    elif action == "badge":
        await send_badge_menu(chat_id, callback.from_user.id)
    elif action == "ref":
        await safe_send(chat_id, referral_text(callback.from_user.id), reply_markup=private_kb(chat_id))
    elif action == "weekly":
        await safe_send(chat_id, weekly_text(), reply_markup=private_kb(chat_id))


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


@router.callback_query(F.data.startswith("buy:"))
async def cb_buy_item(callback: CallbackQuery):
    key = callback.data.split(":", 1)[1]
    item = SHOP_ITEMS.get(key)
    if not item:
        await callback.answer()
        return
    u = callback.from_user
    row = get_or_create_user(u.id, u.full_name)
    name, price, _ = item
    if row["coins"] < price:
        await callback.answer(f"Yetarli tangangiz yo'q! (Kerak: {price} 🪙)", show_alert=True)
        return
    conn.execute("UPDATE users SET coins = coins - ? WHERE user_id = ?", (price, u.id))
    conn.commit()
    add_item(u.id, key, 1)
    await callback.answer(f"{name} sotib olindi! Sizda: {item_count(u.id, key)} ta", show_alert=True)


@router.callback_query(F.data == "vote2")
async def cb_double_vote(callback: CallbackQuery):
    uid = callback.from_user.id
    game = games.get(user_game_map.get(uid, 0))
    if not game or game.phase != Phase.VOTING or callback.message.chat.id != game.chat_id:
        await callback.answer("Ovoz berish hozir yopiq.", show_alert=True)
        return
    p = game.players.get(uid)
    if not p or not p.is_alive or p.silenced:
        await callback.answer("Siz ovoz bera olmaysiz.", show_alert=True)
        return
    if uid in game.double_votes:
        await callback.answer("Ikki ovoz allaqachon yoqilgan ✅", show_alert=True)
        return
    if item_count(uid, "dvote") <= 0:
        await callback.answer("Sizda 'Ikki ovoz' yo'q. Uni /shop dan sotib oling.", show_alert=True)
        return
    game.double_votes.add(uid)
    await callback.answer("🗳 Ikki ovoz yoqildi! Endi ovoz bersangiz, u 2 ta bo'lib sanaladi.", show_alert=True)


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
        [InlineKeyboardButton(text=f"🎮 Rejim: {game.mode.value[0]}", callback_data="cycle_mode")],
        [InlineKeyboardButton(text="🎭 Rol tanlash (chipta)", callback_data="pickrole")],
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
        f"🎮 Rejim: <b>{game.mode.value[0]}</b>\n"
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
    spawn(lobby_timeout(game))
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
    row = get_or_create_user(user.id, user.full_name)
    shown = (row["badge"] + " " if row["badge"] else "") + user.full_name
    game.players[user.id] = Player(user_id=user.id, name=shown)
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
    await apply_role_requests(game)
    await assign_lovers(game)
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
        caption = f"Sizning rolingiz: <b>{p.role.value}</b>\n<i>{ROLE_DESC[p.role]}</i>{extra}"
        ok = await send_card(p.user_id, ROLE_CARD[p.role], caption) or await safe_send(p.user_id, caption)
        if not ok:
            failed.append(esc(p.name))
    if failed:
        await safe_send(
            chat_id,
            f"⚠️ Quyidagilarga rol yuborib bo'lmadi (botga /start bosmagan yoki bloklagan): {', '.join(failed)}",
        )
    for p in game.players.values():
        if p.is_bot or is_mafia_team(p.role) or p.role == Role.MANIAC:
            continue
        town = [
            x for x in game.players.values()
            if x.user_id != p.user_id and not is_mafia_team(x.role) and x.role != Role.MANIAC
        ]
        if town and use_item(p.user_id, "witness"):
            t = random.choice(town)
            await safe_send(
                p.user_id,
                f"🔍 Ishonch guvohi: <b>{esc(t.name)}</b> mafiya ham, manyak ham emas. Unga ishonishingiz mumkin!",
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
async def run_game(game: Game, start: str = "night") -> None:
    phase = start
    try:
        while True:
            if phase == "night":
                save_game(game, "night")
                await night_phase(game)
                if await finish_if_over(game):
                    return
                phase = "day"
            if phase == "day":
                save_game(game, "day")
                await day_phase(game)
                phase = "voting"
            if phase == "voting":
                save_game(game, "voting")
                await voting_phase(game)
                if await finish_if_over(game):
                    return
                phase = "night"
    except asyncio.CancelledError:
        raise
    except Exception:
        log.exception("O'yinda kutilmagan xato")
        await safe_send(game.chat_id, "⚠️ O'yinda xatolik yuz berdi va u to'xtatildi.")
        await notify_admins(f"⚠️ O'yinda xato (chat {game.chat_id}):\n<code>{esc(traceback.format_exc()[-1500:])}</code>")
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
    game.report_first = {}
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
    await wait_event(game.event, NIGHT_SECONDS * game.speed)
    remaining = NIGHT_MIN_SECONDS - (loop.time() - t0)
    if remaining > 0:
        await asyncio.sleep(remaining)
    await resolve_night(game)
    await afk_sweep(game, game.expected, game.acted)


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
    if kind == "report":
        if uid not in game.report_first:
            game.report_first[uid] = target_id
            rest = [x for x in night_targets(game, p, kind) if x.user_id != target_id]
            await callback.answer()
            await safe_edit(
                callback.message,
                f"📰 Birinchisi: <b>{esc(game.players[target_id].name)}</b>. Endi ikkinchisini tanlang:",
                reply_markup=players_keyboard(rest, "act:report"),
            )
            return
        if target_id == game.report_first[uid]:
            await callback.answer("Boshqa o'yinchini tanlang.", show_alert=True)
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
    defended = set(night.get("defend", {}).values())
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
        is_mafia = t.role in (Role.MAFIA, Role.ADVOCATE) and tgt not in defended
        if game.players[actor].is_bot:
            if is_mafia:
                game.known_mafias.add(tgt)
        else:
            res = "🤵🏼 Mafia" if is_mafia else "👨🏼 Tinch aholi"
            await safe_send(actor, f"🔍 Tekshiruv natijasi: <b>{esc(t.name)}</b> — {res}")

    # Jurnalist
    for actor, second in night.get("report", {}).items():
        first_id = game.report_first.get(actor)
        a = game.players.get(actor)
        if first_id is None or not a or a.is_bot:
            continue
        x, y = game.players[first_id], game.players[second]

        def team(r: Role) -> str:
            return "mafia" if is_mafia_team(r) else ("maniac" if r == Role.MANIAC else "town")

        same = team(x.role) == team(y.role)
        await safe_send(
            actor,
            f"📰 <b>{esc(x.name)}</b> va <b>{esc(y.name)}</b>: "
            + ("🟰 bir jamoada" if same else "↔️ turli jamoalarda"),
        )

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
    for partner in await link_deaths(game, deaths):
        notes.append(f"💔 <b>{esc(partner.name)}</b> sevgilisining o'limiga chiday olmadi va vafot etdi. Roli: {partner.role.value}")

    # Shantajchi
    if silence is not None and silence in game.players and game.players[silence].is_alive:
        s = game.players[silence]
        if not s.is_bot and use_item(s.user_id, "nosilence"):
            notes.append(f"🤐 Shantajchi <b>{esc(s.name)}</b> ni jim qilmoqchi bo'ldi, lekin himoya ishladi!")
            await safe_send(s.user_id, "🤐 Shantaj himoyasi ishladi, sizni jim qila olmadi!")
        else:
            s.silenced = True
            notes.append(f"🗣 Shantajchi <b>{esc(s.name)}</b> ni jim qildi: u bugun gapira va ovoz bera olmaydi.")
            if not s.is_bot:
                await restrict_user(game.chat_id, s.user_id)
                await safe_send(s.user_id, "🗣 Sizga shantaj qilindi: bugun gapira va ovoz bera olmaysiz.")

    game.history.append(night_history_text(game, night, deaths))
    report = [f"🌅 <b>{game.day_count}-kun boshlandi!</b>", ""]
    if deaths:
        for v in deaths:
            report.append(f"💀 <b>{esc(v.name)}</b> kechasi o'ldirildi. Roli: {v.role.value}")
    else:
        report.append("🕊 Tun tinch o'tdi, hech kim o'lmadi.")
    report += notes
    await safe_send(game.chat_id, "\n".join(report))
    await asyncio.gather(*(last_word(game, v) for v in deaths if not v.is_bot))


async def day_phase(game: Game) -> None:
    game.phase = Phase.DAY
    await set_group_perms(game.chat_id, game.orig_perms or FULL_PERMS)
    names = ", ".join(esc(p.name) for p in alive_players(game))
    await safe_send(
        game.chat_id,
        f"🗣 <b>Muhokama vaqti ({int(DAY_SECONDS * game.speed)} soniya)!</b>\n\n🧍 Tirik o'yinchilar: {names}",
        reply_markup=game_keyboard(),
    )
    await asyncio.sleep(DAY_SECONDS * game.speed)


async def voting_phase(game: Game) -> None:
    game.phase = Phase.VOTING
    game.votes = {}
    game.double_votes = set()
    game.event = asyncio.Event()
    alive = alive_players(game)
    game.expected = {p.user_id for p in alive if not p.is_bot and not p.silenced}
    await safe_send(
        game.chat_id,
        f"⚖️ <b>Ovoz berish boshlandi!</b> ({int(VOTE_SECONDS * game.speed)} soniya) Kimni osamiz?",
        reply_markup=players_keyboard(alive, "vote", skip=True, role_btn=True),
    )
    ai_voting(game)

    loop = asyncio.get_running_loop()
    t0 = loop.time()
    if not game.expected:
        game.event.set()
    await wait_event(game.event, VOTE_SECONDS * game.speed)
    remaining = VOTE_MIN_SECONDS - (loop.time() - t0)
    if remaining > 0:
        await asyncio.sleep(remaining)
    await process_voting(game)
    await afk_sweep(game, game.expected, set(game.votes))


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
    weights: Dict[int, int] = {}
    for voter, tgt in game.votes.items():
        weight, tag = 1, ""
        if voter in game.double_votes and use_item(voter, "dvote"):
            weight, tag = 2, " x2"
        counts[tgt] = counts.get(tgt, 0) + weight
        weights[voter] = weight
        voters.setdefault(tgt, []).append(esc(game.players[voter].name) + tag)

    lines = []
    for tgt, n in sorted(counts.items(), key=lambda x: -x[1]):
        label = "⏭ Hech kim" if tgt == 0 else esc(game.players[tgt].name)
        lines.append(f"• {label}: {n} ovoz ← {', '.join(voters[tgt])}")
    await safe_send(game.chat_id, "📊 <b>Ovoz berish natijasi:</b>\n" + "\n".join(lines))
    game.history.append(f"⚖️ <b>{game.day_count}-kun ovoz berish:</b>\n" + "\n".join(lines))

    top = max(counts.values())
    leaders = [t for t, c in counts.items() if c == top]
    if len(leaders) > 1:
        await safe_send(game.chat_id, "⚖️ Ovozlar teng keldi, hech kim osilmadi.")
        return
    if leaders[0] == 0:
        await safe_send(game.chat_id, "🕊 Shahar hech kimni osmaslikka qaror qildi.")
        return
    if not await trial_phase(game, game.players[leaders[0]], counts, weights):
        return
    executed = game.players[leaders[0]]
    if not executed.is_bot and use_item(executed.user_id, "rope"):
        await safe_send(
            game.chat_id,
            f"🪢 <b>{esc(executed.name)}</b> osilmoqchi edi, lekin arqon uzilib ketdi va u tirik qoldi!",
        )
        return
    executed.is_alive = False
    await safe_send(game.chat_id, f"🔨 <b>{esc(executed.name)}</b> osildi! Roli: {executed.role.value}")
    if not executed.is_bot:
        await restrict_user(game.chat_id, executed.user_id)
    game.history.append(f"🔨 {esc(executed.name)} osildi ({executed.role.value})")
    for partner in await link_deaths(game, [executed]):
        game.history.append(f"💔 {esc(partner.name)} sevgilisi bilan birga vafot etdi ({partner.role.value})")
        await safe_send(
            game.chat_id,
            f"💔 <b>{esc(partner.name)}</b> sevgilisining o'limiga chiday olmadi va vafot etdi. Roli: {partner.role.value}",
        )
    await last_word(game, executed)


# ======================= SUD: OQLANISH VA YAKUNIY QAROR =======================
DEFENSE_SECONDS = 10
CONFIRM_SECONDS = 10
CONFIRM_MIN_SECONDS = 5

DEFENSE_TEXTS = [
    "Men begunohman! Menga ishoning, men mafiya emasman.",
    "Nega aynan men? Yaxshilab o'ylab ko'ring, xato qilyapsizlar!",
    "Men tinch aholiman va shaharga yordam berishga harakat qilyapman.",
    "Meni osib mafiyaga yordam berasizlar. Aynan shuni ular xohlaydi!",
    "Kecha hech kimga zarar yetkazmadim, so'zimga ishoning.",
    "Xato qilsangiz afsuslanasiz. Menga yana bir imkon bering!",
]


def ai_cancel_vote(game: Game, bp: Player, accused: Player) -> bool:
    diff = game.difficulty.value[1]
    if is_mafia_team(bp.role):
        return is_mafia_team(accused.role) and random.random() < 0.8
    if bp.role == Role.MANIAC or accused.user_id in game.known_mafias:
        return False
    return random.random() < {1: 0.5, 2: 0.35, 3: 0.2, 4: 0.1}[diff]


def trial_remaining(game: Game) -> int:
    return game.trial_total - sum(game.trial_weights.get(v, 1) for v in game.trial_cancel)


def render_trial(game: Game, final: bool = False) -> str:
    accused = game.players[game.trial_accused]
    voters = ", ".join(esc(game.players[v].name) for v in sorted(game.trial_voters)) or "yo'q"
    cancelled = ", ".join(esc(game.players[v].name) for v in sorted(game.trial_cancel)) or "hozircha yo'q"
    text = (
        f"⚖️ <b>Yakuniy qaror:</b> {esc(accused.name)} osilsinmi?\n\n"
        f"🗣 Unga ovoz berganlar: {voters}\n"
        f"🕊 Ovozini bekor qilganlar: {cancelled}\n"
        f"📊 Qolgan ovozlar: {trial_remaining(game)}"
    )
    if not final:
        text += f"\n\nOvoz berganlar, tugmani tanlang ({CONFIRM_SECONDS} soniya). Tanlamasangiz, ovozingiz qoladi."
    return text


def trial_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🔨 Osish", callback_data="tr:keep"),
                InlineKeyboardButton(text="🕊 Ovozni bekor qilish", callback_data="tr:cancel"),
            ]
        ]
    )


async def edit_group_msg(chat_id: int, message_id: Optional[int], text: str, kb=None) -> None:
    if not message_id:
        return
    try:
        await bot.edit_message_text(text, chat_id=chat_id, message_id=message_id, reply_markup=kb)
    except TelegramBadRequest:
        pass
    except Exception:
        log.exception("edit_message_text xatosi")


async def trial_phase(game: Game, accused: Player, counts: Dict[int, int], weights: Dict[int, int]) -> bool:
    """True qaytarsa, hukm kuchda qoladi (osiladi). False bo'lsa, o'yinchi osilmaydi."""
    chat = game.chat_id
    game.phase = Phase.TRIAL
    game.trial_accused = accused.user_id
    game.trial_text = None
    game.trial_decided = set()
    game.trial_cancel = set()
    game.trial_weights = dict(weights)
    game.trial_total = counts.get(accused.user_id, 0)
    name = esc(accused.name)

    # 1-bosqich: oqlanish
    game.trial_stage = "defense"
    await safe_send(
        chat,
        f"⚖️ <b>{name}</b> eng ko'p ovoz oldi ({game.trial_total} ta) va osilishi mumkin!\n"
        f"U o'zini oqlash uchun so'z oladi ({DEFENSE_SECONDS} soniya)...",
    )
    if accused.is_bot:
        await asyncio.sleep(2)
        game.trial_text = random.choice(DEFENSE_TEXTS)
    else:
        listing = "\n".join(f"{i + 1}. {t}" for i, t in enumerate(DEFENSE_TEXTS))
        b = InlineKeyboardBuilder()
        for i in range(len(DEFENSE_TEXTS)):
            b.button(text=str(i + 1), callback_data=f"def:{i}")
        b.adjust(3)
        ok = await safe_send(
            accused.user_id,
            f"⚖️ <b>Siz osilmoqchisiz!</b> O'zingizni oqlash uchun gapni tanlang:\n\n{listing}",
            reply_markup=b.as_markup(),
        )
        if ok:
            game.event = asyncio.Event()
            await wait_event(game.event, DEFENSE_SECONDS)
    game.trial_stage = ""
    if game.trial_text:
        await safe_send(chat, f"🗣 <b>{name}</b> o'zini oqladi:\n«{esc(game.trial_text)}»")
    else:
        await safe_send(chat, f"🤐 <b>{name}</b> hech narsa deya olmadi.")

    # 2-bosqich: unga ovoz berganlar yakuniy qaror qiladi
    game.trial_voters = {v for v, t in game.votes.items() if t == accused.user_id and v in game.players}
    for v in game.trial_voters:
        voter = game.players[v]
        if voter.is_bot:
            game.trial_decided.add(v)
            if ai_cancel_vote(game, voter, accused):
                game.trial_cancel.add(v)
    humans = {v for v in game.trial_voters if not game.players[v].is_bot}
    game.trial_stage = "confirm"
    game.event = asyncio.Event()
    if not humans:
        game.event.set()
    game.trial_msg_id = None
    try:
        msg = await bot.send_message(chat, render_trial(game), reply_markup=trial_keyboard())
        game.trial_msg_id = msg.message_id
    except Exception:
        log.exception("Yakuniy qaror xabari yuborilmadi")

    loop = asyncio.get_running_loop()
    t0 = loop.time()
    await wait_event(game.event, CONFIRM_SECONDS)
    remaining_wait = CONFIRM_MIN_SECONDS - (loop.time() - t0)
    if remaining_wait > 0:
        await asyncio.sleep(remaining_wait)
    game.trial_stage = ""

    remaining = trial_remaining(game)
    top_other = max((c for t, c in counts.items() if t != accused.user_id), default=0)
    hang = remaining > top_other and remaining > 0
    await edit_group_msg(chat, game.trial_msg_id, render_trial(game, final=True))
    if hang and await judge_review(game, accused):
        hang = False
        game.history.append(f"⚖️ Sudya {accused.name} ning osilishini to'xtatdi")
        await safe_send(chat, f"⚖️ Noma'lum kuch hukmni to'xtatdi! <b>{name}</b> osilmadi!")
    elif hang:
        await safe_send(chat, "🔨 Ovozlar yetarli, hukm o'z kuchida qoldi!")
    else:
        await safe_send(chat, f"🕊 Ovozlar bekor qilingani uchun <b>{name}</b> osilmadi!")
    game.trial_accused = None
    return hang


@router.callback_query(F.data.startswith("def:"))
async def cb_defense(callback: CallbackQuery):
    uid = callback.from_user.id
    game = games.get(user_game_map.get(uid, 0))
    if not game or game.phase != Phase.TRIAL or game.trial_stage != "defense" or game.trial_accused != uid:
        await callback.answer("Bu tugma endi ishlamaydi.", show_alert=True)
        return
    if game.trial_text:
        await callback.answer("Siz allaqachon tanlagansiz!", show_alert=True)
        return
    idx = int(callback.data.split(":")[1])
    if not 0 <= idx < len(DEFENSE_TEXTS):
        await callback.answer()
        return
    game.trial_text = DEFENSE_TEXTS[idx]
    await callback.answer()
    await safe_edit(callback.message, f"✅ Siz tanladingiz: «{esc(game.trial_text)}»")
    game.event.set()


@router.callback_query(F.data.in_({"tr:keep", "tr:cancel"}))
async def cb_trial(callback: CallbackQuery):
    uid = callback.from_user.id
    game = games.get(user_game_map.get(uid, 0))
    if (
        not game
        or game.phase != Phase.TRIAL
        or game.trial_stage != "confirm"
        or callback.message.chat.id != game.chat_id
    ):
        await callback.answer("Hozir bu tugma ishlamaydi.", show_alert=True)
        return
    if uid not in game.trial_voters:
        await callback.answer("Faqat shu o'yinchiga ovoz bergan odamlar qaror qila oladi.", show_alert=True)
        return
    if callback.data == "tr:cancel":
        game.trial_cancel.add(uid)
        await callback.answer("🕊 Ovozingiz bekor qilindi.")
    else:
        game.trial_cancel.discard(uid)
        await callback.answer("🔨 Ovozingiz o'z kuchida qoldi.")
    game.trial_decided.add(uid)
    await edit_group_msg(game.chat_id, game.trial_msg_id, render_trial(game), trial_keyboard())
    humans = {v for v in game.trial_voters if not game.players[v].is_bot}
    if humans <= game.trial_decided:
        game.event.set()


# ======================= KUNLIK BONUS =======================
def claim_bonus(uid: int, name: str) -> str:
    row = get_or_create_user(uid, name)
    now = int(time.time())
    last = row["last_bonus"] or 0
    if now - last < BONUS_COOLDOWN:
        left = BONUS_COOLDOWN - (now - last)
        return f"⏳ Kunlik bonus hali tayyor emas. {left // 3600} soat {(left % 3600) // 60} daqiqadan keyin qaytib keling."
    streak = (row["bonus_streak"] or 0) + 1 if last and now - last <= BONUS_STREAK_WINDOW else 1
    amount = BONUS_BASE + BONUS_STEP * (min(streak, BONUS_MAX_STREAK) - 1)
    if row["vip"]:
        amount *= 2
    conn.execute(
        "UPDATE users SET coins = coins + ?, last_bonus = ?, bonus_streak = ? WHERE user_id = ?",
        (amount, now, streak, uid),
    )
    conn.commit()
    text = f"🎁 Kunlik bonus: <b>+{amount} 🪙</b>\n🔥 Ketma-ket kunlar: {streak}"
    if streak >= 7 and grant_achievement(uid, "streak7"):
        nm, _, reward = ACHIEVEMENTS["streak7"]
        text += f"\n🏆 Yangi yutuq: <b>{nm}</b> (+{reward} 🪙)"
    return text


@router.message(Command("bonus"))
async def cmd_bonus(message: Message):
    await message.answer(claim_bonus(message.from_user.id, message.from_user.full_name))


# ======================= YUTUQLAR =======================
def grant_achievement(uid: int, key: str) -> bool:
    cur = conn.execute("INSERT OR IGNORE INTO achievements (user_id, ach_key) VALUES (?, ?)", (uid, key))
    if cur.rowcount > 0:
        conn.execute("UPDATE users SET coins = coins + ? WHERE user_id = ?", (ACHIEVEMENTS[key][2], uid))
        conn.commit()
        return True
    conn.commit()
    return False


def check_achievements(uid: int, role: Optional[Role], won: bool) -> List[str]:
    row = conn.execute("SELECT wins, games_played, coins FROM users WHERE user_id = ?", (uid,)).fetchone()
    if not row:
        return []
    conditions = {
        "first_win": won and row["wins"] >= 1,
        "games_10": row["games_played"] >= 10,
        "games_50": row["games_played"] >= 50,
        "wins_10": row["wins"] >= 10,
        "mafia_win": won and is_mafia_team(role),
        "maniac_win": won and role == Role.MANIAC,
        "doctor_win": won and role == Role.DOCTOR,
        "detective_win": won and role == Role.DETECTIVE,
        "rich": row["coins"] >= 1000,
    }
    return [k for k, ok in conditions.items() if ok and grant_achievement(uid, k)]


def achievements_text(uid: int) -> str:
    got = {r["ach_key"] for r in conn.execute("SELECT ach_key FROM achievements WHERE user_id = ?", (uid,))}
    lines = [
        f"{'✅' if k in got else '🔒'} <b>{name}</b>: {desc} (+{reward} 🪙)"
        for k, (name, desc, reward) in ACHIEVEMENTS.items()
    ]
    return f"🏆 <b>Yutuqlar ({len(got)}/{len(ACHIEVEMENTS)})</b>\n\n" + "\n".join(lines)


def achievement_summary(uid: int) -> str:
    n = conn.execute("SELECT COUNT(*) FROM achievements WHERE user_id = ?", (uid,)).fetchone()[0]
    return f"\n🏆 Yutuqlar: {n}/{len(ACHIEVEMENTS)}"


@router.message(Command("achievements"))
async def cmd_achievements(message: Message):
    await message.answer(achievements_text(message.from_user.id))


# ======================= BELGILAR =======================
async def send_badge_menu(chat_id: int, uid: int) -> None:
    owned = [k for k in BADGES if item_count(uid, f"badge_{k}") > 0]
    if not owned:
        await safe_send(chat_id, "Sizda hali belgi yo'q. Uni /shop dan sotib oling.")
        return
    b = InlineKeyboardBuilder()
    for k in owned:
        b.button(text=f"{BADGES[k][0]} {BADGES[k][1]}", callback_data=f"setbadge:{k}")
    b.button(text="❌ Belgisiz", callback_data="setbadge:none")
    b.adjust(2)
    await safe_send(
        chat_id,
        "🏅 Qaysi belgini taqmoqchisiz? Belgi keyingi o'yinga qo'shilganingizda ismingiz yonida ko'rinadi.",
        reply_markup=b.as_markup(),
    )


@router.message(Command("badge"))
async def cmd_badge(message: Message):
    await send_badge_menu(message.chat.id, message.from_user.id)


@router.callback_query(F.data.startswith("badge:"))
async def cb_buy_badge(callback: CallbackQuery):
    key = callback.data.split(":", 1)[1]
    if key not in BADGES:
        await callback.answer()
        return
    u = callback.from_user
    row = get_or_create_user(u.id, u.full_name)
    emoji, name, price = BADGES[key]
    if item_count(u.id, f"badge_{key}") > 0:
        await callback.answer(f"{emoji} {name} sizda bor. Uni /badge orqali taqing.", show_alert=True)
        return
    if row["coins"] < price:
        await callback.answer(f"Yetarli tangangiz yo'q! (Kerak: {price} 🪙)", show_alert=True)
        return
    conn.execute("UPDATE users SET coins = coins - ?, badge = ? WHERE user_id = ?", (price, emoji, u.id))
    conn.commit()
    add_item(u.id, f"badge_{key}", 1)
    await callback.answer(f"{emoji} {name} belgisi sotib olindi va taqildi!", show_alert=True)


@router.callback_query(F.data.startswith("setbadge:"))
async def cb_set_badge(callback: CallbackQuery):
    key = callback.data.split(":", 1)[1]
    uid = callback.from_user.id
    if key == "none":
        conn.execute("UPDATE users SET badge = '' WHERE user_id = ?", (uid,))
        conn.commit()
        await callback.answer("Belgi olib tashlandi.")
        await safe_edit(callback.message, "🏅 Belgi olib tashlandi.")
        return
    if key not in BADGES or item_count(uid, f"badge_{key}") <= 0:
        await callback.answer("Bu belgi sizda yo'q.", show_alert=True)
        return
    conn.execute("UPDATE users SET badge = ? WHERE user_id = ?", (BADGES[key][0], uid))
    conn.commit()
    await callback.answer("Belgi taqildi!")
    await safe_edit(callback.message, f"🏅 Belgingiz: {BADGES[key][0]} {BADGES[key][1]}")


# ======================= ROL CHIPTASI =======================
TICKET_ROLES = [
    Role.DOCTOR, Role.DETECTIVE, Role.BODYGUARD, Role.BLACKMAILER,
    Role.THIEF, Role.JOURNALIST, Role.JUDGE, Role.CITIZEN,
]


@router.callback_query(F.data == "pickrole")
async def cb_pickrole(callback: CallbackQuery):
    uid = callback.from_user.id
    game = games.get(callback.message.chat.id)
    if not game or game.phase != Phase.LOBBY:
        await callback.answer("Lobby yopilgan.", show_alert=True)
        return
    if uid not in game.players:
        await callback.answer("Avval o'yinga qo'shiling.", show_alert=True)
        return
    if item_count(uid, "ticket") <= 0:
        await callback.answer("Sizda Rol chiptasi yo'q. Uni /shop dan sotib oling.", show_alert=True)
        return
    b = InlineKeyboardBuilder()
    for r in TICKET_ROLES:
        b.button(text=r.value, callback_data=f"rr:{r.name}")
    b.button(text="❌ Bekor qilish", callback_data="rr:none")
    b.adjust(2)
    ok = await safe_send(
        uid,
        "🎭 <b>Rol chiptasi:</b> xohlagan rolingizni tanlang.\n"
        "O'yin boshlanganda shu rol mavjud bo'lsa va sizga mafiya yoki manyak roli tushmasa, rollar almashtiriladi. "
        "Aks holda chipta saqlanib qoladi.",
        reply_markup=b.as_markup(),
    )
    await callback.answer(
        "Rol tanlash menyusi shaxsiy chatga yuborildi." if ok else "Avval botga shaxsiy chatda /start bosing.",
        show_alert=True,
    )


@router.callback_query(F.data.startswith("rr:"))
async def cb_role_request(callback: CallbackQuery):
    uid = callback.from_user.id
    game = games.get(user_game_map.get(uid, 0))
    if not game or game.phase != Phase.LOBBY:
        await callback.answer("Lobby yopilgan.", show_alert=True)
        return
    val = callback.data.split(":", 1)[1]
    if val == "none":
        game.role_requests.pop(uid, None)
        await callback.answer()
        await safe_edit(callback.message, "❌ Rol so'rovi bekor qilindi.")
        return
    try:
        role = Role[val]
    except KeyError:
        await callback.answer()
        return
    if role not in TICKET_ROLES or item_count(uid, "ticket") <= 0:
        await callback.answer("Bu rolni tanlab bo'lmaydi.", show_alert=True)
        return
    game.role_requests[uid] = role
    await callback.answer()
    await safe_edit(callback.message, f"✅ So'rov qabul qilindi: <b>{role.value}</b>\nO'yin boshlanganda natijani bilasiz.")


async def apply_role_requests(game: Game) -> None:
    reqs = list(game.role_requests.items())
    random.shuffle(reqs)
    for uid, want in reqs:
        p = game.players.get(uid)
        if not p or p.is_bot or item_count(uid, "ticket") <= 0:
            continue
        if p.role == want:
            await safe_send(uid, f"🎭 Rolingiz allaqachon {want.value} edi, chipta saqlandi.")
            continue
        if is_mafia_team(p.role) or p.role == Role.MANIAC:
            await safe_send(uid, "🎭 Chipta bu o'yinda ishlamadi, u saqlanib qoldi.")
            continue
        holder = next((q for q in game.players.values() if q.role == want and q.user_id != uid), None)
        if not holder:
            await safe_send(uid, f"🎭 Bu o'yinda {want.value} roli yo'q, chipta saqlandi.")
            continue
        if not use_item(uid, "ticket"):
            continue
        p.role, holder.role = want, p.role
        await safe_send(uid, f"🎭 Chipta ishladi! Endi siz: {want.value}")
    game.role_requests.clear()


# ======================= O'YIN HOLATINI SAQLASH VA TIKLASH =======================
def save_game(game: Game, nxt: str) -> None:
    try:
        data = {
            "chat_id": game.chat_id,
            "host_id": game.host_id,
            "next": nxt,
            "difficulty": game.difficulty.name,
            "day_count": game.day_count,
            "known_mafias": sorted(game.known_mafias),
            "checked": sorted(game.checked),
            "perms_changed": game.perms_changed,
            "mode": game.mode.name,
            "lovers": game.lovers,
            "history": game.history,
            "orig_perms": game.orig_perms.model_dump(exclude_none=True) if game.orig_perms else None,
            "players": [
                {
                    "id": p.user_id,
                    "name": p.name,
                    "role": p.role.name if p.role else None,
                    "alive": p.is_alive,
                    "bot": p.is_bot,
                    "silenced": p.silenced,
                    "afk": p.afk,
                    "power_used": p.power_used,
                }
                for p in game.players.values()
            ],
        }
        conn.execute(
            "INSERT OR REPLACE INTO active_games (chat_id, data, updated_at) VALUES (?, ?, ?)",
            (game.chat_id, json.dumps(data, ensure_ascii=False), int(time.time())),
        )
        conn.commit()
    except Exception:
        log.exception("save_game xatosi")


async def restore_games() -> None:
    rows = conn.execute("SELECT chat_id, data, updated_at FROM active_games").fetchall()
    now = int(time.time())
    for r in rows:
        try:
            d = json.loads(r["data"])
            game = Game(chat_id=d["chat_id"], host_id=d["host_id"], difficulty=Difficulty[d["difficulty"]])
            game.day_count = d["day_count"]
            game.known_mafias = set(d.get("known_mafias", []))
            game.checked = set(d.get("checked", []))
            game.perms_changed = bool(d.get("perms_changed"))
            game.mode = Mode[d.get("mode", "STANDARD")]
            game.lovers = list(d.get("lovers", []))
            game.history = list(d.get("history", []))
            if d.get("orig_perms"):
                game.orig_perms = ChatPermissions(**d["orig_perms"])
            for pd in d["players"]:
                game.players[pd["id"]] = Player(
                    user_id=pd["id"],
                    name=pd["name"],
                    role=Role[pd["role"]] if pd["role"] else None,
                    is_alive=pd["alive"],
                    is_bot=pd["bot"],
                    silenced=pd["silenced"],
                    afk=pd.get("afk", 0),
                    power_used=pd.get("power_used", False),
                )
            nxt = d["next"]
        except Exception:
            log.exception("Saqlangan o'yinni o'qib bo'lmadi (chat %s)", r["chat_id"])
            conn.execute("DELETE FROM active_games WHERE chat_id = ?", (r["chat_id"],))
            conn.commit()
            continue
        if now - r["updated_at"] > RESUME_MAX_AGE:
            game.perms_changed = True
            await safe_send(game.chat_id, "⌛ Bot uzoq vaqt o'chib qolgani uchun o'yin yopildi.")
            await cleanup_game(game)
            continue
        game.phase = Phase.STARTING
        games[game.chat_id] = game
        for uid, p in game.players.items():
            if not p.is_bot:
                user_game_map[uid] = game.chat_id
        await safe_send(game.chat_id, "♻️ Bot qayta ishga tushdi, o'yin davom etadi. Joriy bosqich boshidan boshlanadi.")
        game.task = asyncio.create_task(run_game(game, nxt))
        log.info("O'yin tiklandi: chat %s, bosqich %s", game.chat_id, nxt)


# ======================= YORDAMCHI FON VAZIFALAR =======================
_bg_tasks: Set["asyncio.Task"] = set()


def spawn(coro) -> "asyncio.Task":
    t = asyncio.create_task(coro)
    _bg_tasks.add(t)
    t.add_done_callback(_bg_tasks.discard)
    return t


async def notify_admins(text: str) -> None:
    for aid in ADMIN_IDS:
        await safe_send(aid, text)


async def lobby_timeout(game: Game) -> None:
    await asyncio.sleep(LOBBY_TIMEOUT)
    if games.get(game.chat_id) is game and game.phase == Phase.LOBBY:
        await safe_send(game.chat_id, "⌛ Lobby 10 daqiqa ichida boshlanmagani uchun yopildi. Yangi o'yin: /newgame")
        await cleanup_game(game)


# ======================= ROL KARTALARI =======================
ROLE_CARD = {r: r.name.lower() for r in Role}
card_cache: Dict[str, str] = {}


async def send_card(uid: int, name: str, caption: str) -> bool:
    """cards/<name>.png rasmini faqat shu o'yinchiga yuboradi. Fayl yo'q bo'lsa False qaytaradi."""
    path = CARDS_DIR / f"{name}.png"
    try:
        if name in card_cache:
            await bot.send_photo(uid, card_cache[name], caption=caption)
        elif path.exists():
            msg = await bot.send_photo(uid, FSInputFile(path), caption=caption)
            card_cache[name] = msg.photo[-1].file_id
        else:
            return False
        return True
    except (TelegramForbiddenError, TelegramBadRequest):
        return False
    except Exception:
        log.exception("Karta yuborilmadi")
        return False


# ======================= AFK HIMOYASI =======================
async def afk_sweep(game: Game, expected: Set[int], acted: Set[int]) -> None:
    kicked: List[Player] = []
    for uid in list(expected):
        p = game.players.get(uid)
        if not p or p.is_bot or not p.is_alive:
            continue
        if uid in acted:
            p.afk = 0
            continue
        p.afk += 1
        if p.afk >= AFK_LIMIT:
            kicked.append(p)
        else:
            await safe_send(uid, "⚠️ Siz harakatsiz qoldingiz. Yana bir marta shunday bo'lsa, o'yindan chetlatilasiz!")
    for p in kicked:
        p.is_alive = False
        await restrict_user(game.chat_id, p.user_id)
        game.history.append(f"😴 {esc(p.name)} harakatsizligi uchun chetlatildi ({p.role.value})")
        await safe_send(
            game.chat_id,
            f"😴 <b>{esc(p.name)}</b> uzoq vaqt harakatsiz qolgani uchun o'yindan chetlatildi. Roli: {p.role.value}",
        )
        for partner in await link_deaths(game, [p]):
            await safe_send(
                game.chat_id,
                f"💔 <b>{esc(partner.name)}</b> sevgilisining o'limiga chiday olmadi va vafot etdi. Roli: {partner.role.value}",
            )


# ======================= SEVISHGANLAR =======================
async def assign_lovers(game: Game) -> None:
    count = len(game.players)
    if game.mode == Mode.CLASSIC or not (game.mode == Mode.CHAOS or count >= 10):
        return
    a, b = random.sample(list(game.players), 2)
    game.lovers = [a, b]
    for x, y in ((a, b), (b, a)):
        if not game.players[x].is_bot:
            caption = (
                f"💘 Siz <b>{esc(game.players[y].name)}</b> bilan sevishganlarsiz!\n"
                "Biringiz o'lsangiz, ikkinchingiz ham o'lasiz."
            )
            await send_card(x, "lovers", caption) or await safe_send(x, caption)


async def link_deaths(game: Game, dead: List[Player]) -> List[Player]:
    out: List[Player] = []
    if len(game.lovers) != 2:
        return out
    for d in dead:
        if d.user_id in game.lovers:
            pid = game.lovers[0] if game.lovers[1] == d.user_id else game.lovers[1]
            partner = game.players.get(pid)
            if partner and partner.is_alive:
                partner.is_alive = False
                if not partner.is_bot:
                    await restrict_user(game.chat_id, partner.user_id)
                out.append(partner)
    return out


# ======================= SO'NGGI SO'Z VA SUDYA =======================
LAST_WORDS = [
    "Meni qutqara olmadingizlar... Mafiyani toping!",
    "Men tinch aholi edim, o'chimni oling!",
    "Ehtiyot bo'ling, mafiya orangizda!",
    "Xayr, do'stlar. Omad tilayman!",
    "Shubhalanganim to'g'ri chiqdi, lekin kech bo'ldi...",
    "Bu hali tugamadi. Adolat g'alaba qiladi!",
]


async def last_word(game: Game, p: Player) -> None:
    if p.is_bot:
        return
    ev = asyncio.Event()
    game.lw_events[p.user_id] = ev
    b = InlineKeyboardBuilder()
    for i in range(len(LAST_WORDS)):
        b.button(text=str(i + 1), callback_data=f"lw:{i}")
    b.adjust(3)
    listing = "\n".join(f"{i + 1}. {t}" for i, t in enumerate(LAST_WORDS))
    ok = await safe_send(
        p.user_id,
        f"💬 <b>So'nggi so'z!</b> Guruhga qoldirmoqchi bo'lgan gapingizni tanlang ({LASTWORD_SECONDS} soniya):\n\n{listing}",
        reply_markup=b.as_markup(),
    )
    if ok:
        await wait_event(ev, LASTWORD_SECONDS)
    text = game.lw_text.pop(p.user_id, None)
    game.lw_events.pop(p.user_id, None)
    if text:
        await safe_send(game.chat_id, f"💬 <b>{esc(p.name)}</b> ning so'nggi so'zi:\n«{esc(text)}»")


@router.callback_query(F.data.startswith("lw:"))
async def cb_last_word(callback: CallbackQuery):
    uid = callback.from_user.id
    game = games.get(user_game_map.get(uid, 0))
    if not game or uid not in game.lw_events or uid in game.lw_text:
        await callback.answer("Bu tugma endi ishlamaydi.", show_alert=True)
        return
    idx = int(callback.data.split(":")[1])
    if not 0 <= idx < len(LAST_WORDS):
        await callback.answer()
        return
    game.lw_text[uid] = LAST_WORDS[idx]
    await callback.answer()
    await safe_edit(callback.message, f"✅ Siz tanladingiz: «{esc(LAST_WORDS[idx])}»")
    game.lw_events[uid].set()


async def judge_review(game: Game, accused: Player) -> bool:
    judge = next(
        (p for p in alive_players(game) if p.role == Role.JUDGE and not p.power_used and p.user_id != accused.user_id),
        None,
    )
    if not judge:
        return False
    if judge.is_bot:
        if not is_mafia_team(accused.role) and accused.role != Role.MANIAC and random.random() < 0.6:
            judge.power_used = True
            return True
        return False
    game.judge_pending = judge.user_id
    game.judge_decision = None
    game.event = asyncio.Event()
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="⚖️ Hukmni to'xtatish", callback_data="jd:veto"),
                InlineKeyboardButton(text="🔨 Ruxsat berish", callback_data="jd:allow"),
            ]
        ]
    )
    ok = await safe_send(
        judge.user_id,
        f"⚖️ <b>{esc(accused.name)}</b> osilmoqchi. Siz Sudya sifatida hukmni <b>bir marta</b> to'xtata olasiz ({JUDGE_SECONDS} soniya).",
        reply_markup=kb,
    )
    if ok:
        await wait_event(game.event, JUDGE_SECONDS)
    game.judge_pending = None
    if game.judge_decision == "veto":
        judge.power_used = True
        return True
    return False


@router.callback_query(F.data.in_({"jd:veto", "jd:allow"}))
async def cb_judge(callback: CallbackQuery):
    uid = callback.from_user.id
    game = games.get(user_game_map.get(uid, 0))
    if not game or game.judge_pending != uid:
        await callback.answer("Bu tugma endi ishlamaydi.", show_alert=True)
        return
    game.judge_decision = "veto" if callback.data == "jd:veto" else "allow"
    await callback.answer()
    await safe_edit(callback.message, "⚖️ Qaror qabul qilindi.")
    game.event.set()


# ======================= TARIX, XULOSA, REVANSH =======================
VERBS = {
    "kill": "ni nishonga oldi", "heal": "ni davoladi", "guard": "ni qo'riqladi", "silence": "ni jim qildi",
    "steal": "dan o'g'irladi", "maniac": "ga hujum qildi", "check": "ni tekshirdi",
    "defend": "ni himoya qildi", "report": "ni solishtirdi",
}


def night_history_text(game: Game, night: Dict[str, Dict[int, int]], deaths: List[Player]) -> str:
    lines = [f"🌃 <b>{game.day_count}-tun</b>"]
    for kind, d in night.items():
        for actor, tgt in d.items():
            a, t = game.players.get(actor), game.players.get(tgt)
            if a and t:
                lines.append(f"• {esc(a.name)} ({a.role.value}) {esc(t.name)} {VERBS.get(kind, kind)}")
    lines.append("💀 O'ldi: " + ", ".join(esc(v.name) for v in deaths) if deaths else "🕊 Hech kim o'lmadi")
    return "\n".join(lines)


async def send_long(chat_id: int, text: str, **kw) -> None:
    chunk = ""
    for part in text.split("\n\n"):
        if chunk and len(chunk) + len(part) + 2 > 3800:
            await safe_send(chat_id, chunk, **kw)
            chunk = part
        else:
            chunk = f"{chunk}\n\n{part}" if chunk else part
    if chunk:
        await safe_send(chat_id, chunk, **kw)


last_games: Dict[int, dict] = {}


async def finalize_extras(game: Game) -> None:
    if game.history:
        await send_long(game.chat_id, "📜 <b>O'yin xulosasi</b>\n\n" + "\n\n".join(game.history))
    last_games[game.chat_id] = {
        "humans": [p.user_id for p in game.players.values() if not p.is_bot],
        "bots": sum(1 for p in game.players.values() if p.is_bot),
        "difficulty": game.difficulty,
        "mode": game.mode,
    }
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🔁 Yana o'ynash", callback_data="rematch")]])
    await safe_send(game.chat_id, "🔁 Xuddi shu o'yinchilar bilan yana o'ynaymizmi?", reply_markup=kb)


@router.callback_query(F.data == "rematch")
async def cb_rematch(callback: CallbackQuery):
    chat_id = callback.message.chat.id
    uid = callback.from_user.id
    data = last_games.get(chat_id)
    if not data:
        await callback.answer("Revansh ma'lumoti topilmadi. /newgame yozing.", show_alert=True)
        return
    if uid not in data["humans"]:
        await callback.answer("Faqat oxirgi o'yin ishtirokchilari revansh boshlay oladi.", show_alert=True)
        return
    if chat_id in games:
        await callback.answer("Bu guruhda faol o'yin bor.", show_alert=True)
        return
    if is_banned(uid):
        await callback.answer("Siz bloklangansiz.", show_alert=True)
        return
    last_games.pop(chat_id, None)
    game = Game(chat_id=chat_id, host_id=uid, difficulty=data["difficulty"], mode=data["mode"])
    for pid in data["humans"]:
        if is_banned(pid) or user_game_map.get(pid, chat_id) != chat_id:
            continue
        row = conn.execute("SELECT name, badge FROM users WHERE user_id = ?", (pid,)).fetchone()
        if not row:
            continue
        shown = (row["badge"] + " " if row["badge"] else "") + row["name"]
        game.players[pid] = Player(user_id=pid, name=shown)
        user_game_map[pid] = chat_id
    free = [n for n in BOT_NAMES if n not in {p.name for p in game.players.values()}]
    for _ in range(data["bots"]):
        if len(game.players) >= MAX_PLAYERS or not free:
            break
        bid = -random.randint(10000, 99999)
        while bid in game.players:
            bid = -random.randint(10000, 99999)
        game.players[bid] = Player(user_id=bid, name=free.pop(0), is_bot=True)
    games[chat_id] = game
    spawn(lobby_timeout(game))
    await callback.answer()
    await safe_send(chat_id, render_lobby_text(game), reply_markup=lobby_keyboard(game))


@router.callback_query(F.data == "cycle_mode")
async def cb_cycle_mode(callback: CallbackQuery):
    game = games.get(callback.message.chat.id)
    if not game or game.phase != Phase.LOBBY:
        await callback.answer()
        return
    order = list(Mode)
    game.mode = order[(order.index(game.mode) + 1) % len(order)]
    await callback.answer()
    await refresh_lobby(callback, game)


# ======================= GURUH VA HAFTALIK REYTING =======================
def week_key(offset_days: int = 0) -> str:
    d = datetime.now(timezone.utc)
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}"


def update_group_stats(chat_id: int, uid: int, won: bool) -> None:
    w = 1 if won else 0
    conn.execute("INSERT OR IGNORE INTO chat_stats (chat_id, user_id) VALUES (?, ?)", (chat_id, uid))
    conn.execute("UPDATE chat_stats SET games = games + 1, wins = wins + ? WHERE chat_id = ? AND user_id = ?", (w, chat_id, uid))
    wk = week_key()
    conn.execute("INSERT OR IGNORE INTO weekly_stats (week, user_id) VALUES (?, ?)", (wk, uid))
    conn.execute("UPDATE weekly_stats SET games = games + 1, wins = wins + ? WHERE week = ? AND user_id = ?", (w, wk, uid))
    conn.commit()


def _board(rows, title: str) -> str:
    if not rows:
        return f"{title}\n\nHozircha reyting bo'sh."
    medals = ["🥇", "🥈", "🥉"]
    lines = [
        f"{medals[i] if i < 3 else str(i + 1) + '.'} {esc(r['name'])}: {r['wins']} g'alaba / {r['games']} o'yin"
        for i, r in enumerate(rows)
    ]
    return f"{title}\n\n" + "\n".join(lines)


def weekly_text() -> str:
    rows = conn.execute(
        "SELECT u.name AS name, w.wins AS wins, w.games AS games FROM weekly_stats w "
        "JOIN users u ON u.user_id = w.user_id WHERE w.week = ? AND w.wins > 0 "
        "ORDER BY w.wins DESC, w.games ASC LIMIT 10",
        (week_key(),),
    ).fetchall()
    rewards = " / ".join(str(x) for x in WEEKLY_REWARDS)
    return _board(rows, f"📅 <b>Haftalik reyting ({week_key()})</b>\nHafta oxirida top 3: {rewards} 🪙")


@router.message(Command("weekly"))
async def cmd_weekly(message: Message):
    await message.answer(weekly_text())


@router.message(Command("grouptop"))
async def cmd_grouptop(message: Message):
    if message.chat.type == ChatType.PRIVATE:
        await message.answer("Bu buyruqni guruhda ishlating!")
        return
    rows = conn.execute(
        "SELECT u.name AS name, c.wins AS wins, c.games AS games FROM chat_stats c "
        "JOIN users u ON u.user_id = c.user_id WHERE c.chat_id = ? AND c.wins > 0 "
        "ORDER BY c.wins DESC, c.games ASC LIMIT 10",
        (message.chat.id,),
    ).fetchall()
    await message.answer(_board(rows, "🏆 <b>Guruh reytingi</b>"))


def meta_get(k: str) -> Optional[str]:
    r = conn.execute("SELECT v FROM meta WHERE k = ?", (k,)).fetchone()
    return r["v"] if r else None


def meta_set(k: str, v: str) -> None:
    conn.execute("INSERT OR REPLACE INTO meta (k, v) VALUES (?, ?)", (k, v))
    conn.commit()


async def weekly_rewards() -> None:
    cur = week_key()
    seen = meta_get("week_seen")
    if seen is None:
        meta_set("week_seen", cur)
        return
    if seen == cur:
        return
    top = conn.execute(
        "SELECT w.user_id AS uid, u.name AS name, w.wins AS wins FROM weekly_stats w "
        "JOIN users u ON u.user_id = w.user_id WHERE w.week = ? AND w.wins > 0 "
        "ORDER BY w.wins DESC, w.games ASC LIMIT 3",
        (seen,),
    ).fetchall()
    summary = []
    for i, r in enumerate(top):
        reward = WEEKLY_REWARDS[i]
        conn.execute("UPDATE users SET coins = coins + ? WHERE user_id = ?", (reward, r["uid"]))
        await safe_send(r["uid"], f"🏆 Haftalik reyting ({seen}): siz {i + 1}-o'rinni egalladingiz! +{reward} 🪙")
        summary.append(f"{i + 1}. {esc(r['name'])} ({r['wins']} g'alaba): +{reward} 🪙")
    conn.commit()
    meta_set("week_seen", cur)
    if summary:
        await notify_admins(f"📅 Haftalik reyting ({seen}) mukofotlari:\n" + "\n".join(summary))


async def weekly_loop() -> None:
    while True:
        try:
            await weekly_rewards()
        except Exception:
            log.exception("weekly_rewards xatosi")
        await asyncio.sleep(1800)


# ======================= REFERAL =======================
def referral_text(uid: int) -> str:
    row = conn.execute("SELECT ref_count FROM users WHERE user_id = ?", (uid,)).fetchone()
    n = row["ref_count"] if row and row["ref_count"] else 0
    link = f"https://t.me/{BOT_USERNAME}?start=ref_{uid}"
    return (
        "👥 <b>Do'st taklif qilish</b>\n\n"
        f"Sizning havolangiz:\n{link}\n\n"
        f"Do'stingiz shu havola orqali botga birinchi marta kirsa, ikkalangiz {REF_BONUS} 🪙 olasiz.\n"
        f"Taklif qilganlar: {n} ta"
    )


async def process_referral(message: Message) -> None:
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2 or not parts[1].startswith("ref_"):
        return
    u = message.from_user
    try:
        ref_id = int(parts[1][4:])
    except ValueError:
        return
    row = conn.execute("SELECT joined_at, referred_by, games_played FROM users WHERE user_id = ?", (u.id,)).fetchone()
    if not row or row["referred_by"] or row["games_played"] > 0 or ref_id == u.id:
        return
    joined = row["joined_at"] or 0
    if not joined or time.time() - joined > 600:
        return
    if not conn.execute("SELECT 1 FROM users WHERE user_id = ?", (ref_id,)).fetchone() or is_banned(ref_id):
        return
    conn.execute("UPDATE users SET referred_by = ?, coins = coins + ? WHERE user_id = ?", (ref_id, REF_BONUS, u.id))
    conn.execute("UPDATE users SET coins = coins + ?, ref_count = ref_count + 1 WHERE user_id = ?", (REF_BONUS, ref_id))
    conn.commit()
    await message.answer(f"🎁 Taklif bonusi: +{REF_BONUS} 🪙")
    await safe_send(ref_id, f"🎉 <b>{esc(u.full_name)}</b> sizning havolangiz orqali qo'shildi! +{REF_BONUS} 🪙")


@router.message(Command("ref"))
async def cmd_ref(message: Message):
    await message.answer(referral_text(message.from_user.id))


# ======================= SOVG'A =======================
@router.message(Command("gift"))
async def cmd_gift(message: Message):
    u = message.from_user
    get_or_create_user(u.id, u.full_name)
    if is_banned(u.id):
        return
    usage = (
        "Foydalanish:\n/gift [@username yoki ID yoki ism] [tanga]\n/gift [@username] [buyum]\n"
        "Yoki odamning xabariga javoban: /gift 50\n"
        f"Buyumlar: {', '.join(SHOP_ITEMS)}\nTanga: {GIFT_MIN}-{GIFT_MAX}"
    )
    args = (message.text or "").split()[1:]
    reply = message.reply_to_message
    if reply and reply.from_user and not reply.from_user.is_bot:
        remember_user(reply.from_user)
        target_id, rest = reply.from_user.id, args
    else:
        if len(args) < 2:
            await message.answer(usage)
            return
        rows = find_users(" ".join(args[:-1]))
        if not rows:
            await message.answer("❌ O'yinchi topilmadi. U botga kamida bir marta yozgan bo'lishi kerak.")
            return
        if len(rows) > 1:
            await message.answer("⚠️ Bir nechta o'yinchi topildi. @username yoki ID bilan yozing.")
            return
        target_id, rest = rows[0]["user_id"], [args[-1]]
    if len(rest) != 1:
        await message.answer(usage)
        return
    if target_id == u.id:
        await message.answer("O'zingizga sovg'a qila olmaysiz 🙂")
        return
    if is_banned(target_id):
        await message.answer("Bu o'yinchiga sovg'a yuborib bo'lmaydi.")
        return
    what = rest[0].lower()
    if INT_RE.fullmatch(what):
        amt = int(what)
        bal = conn.execute("SELECT coins FROM users WHERE user_id = ?", (u.id,)).fetchone()["coins"]
        if not GIFT_MIN <= amt <= GIFT_MAX:
            await message.answer(f"Tanga miqdori {GIFT_MIN} dan {GIFT_MAX} gacha bo'lishi kerak.")
            return
        if bal < amt:
            await message.answer("Hisobingizda yetarli tanga yo'q.")
            return
        transfer_coins(u.id, target_id, amt)
        await message.answer(f"🎁 {amt} 🪙 sovg'a yuborildi!")
        await safe_send(target_id, f"🎁 <b>{esc(u.full_name)}</b> sizga {amt} 🪙 sovg'a qildi!")
    elif what in SHOP_ITEMS:
        if not use_item(u.id, what):
            await message.answer("Sizda bu buyum yo'q.")
            return
        add_item(target_id, what, 1)
        name = SHOP_ITEMS[what][0]
        await message.answer(f"🎁 {name} sovg'a yuborildi!")
        await safe_send(target_id, f"🎁 <b>{esc(u.full_name)}</b> sizga {name} sovg'a qildi!")
    else:
        await message.answer(usage)


# ======================= YAKUNLASH =======================
async def end_game(game: Game, winner: Winner) -> None:
    def player_won(p: Player) -> bool:
        if winner == Winner.TOWN:
            return not is_mafia_team(p.role) and p.role != Role.MANIAC
        if winner == Winner.MAFIA:
            return is_mafia_team(p.role)
        if winner == Winner.MANIAC:
            return p.role == Role.MANIAC
        return False

    table = "\n".join(
        f"{'✅' if p.is_alive else '💀'} {esc(p.name)}: {p.role.value}" for p in game.players.values()
    )
    await safe_send(game.chat_id, f"{WINNER_TEXT[winner]}\n\n<b>Rollar:</b>\n{table}\n\nO'yin yakunlandi!")
    await finalize_extras(game)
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
        update_group_stats(game.chat_id, p.user_id, won)
        for ach in check_achievements(p.user_id, p.role, won):
            ach_name, _, ach_reward = ACHIEVEMENTS[ach]
            await safe_send(p.user_id, f"🏆 Yangi yutuq: <b>{ach_name}</b> (+{ach_reward} 🪙)")
        await safe_send(p.user_id, f"{'🏆 Siz g‘alaba qozondingiz!' if won else 'O‘yin tugadi.'} +{gain} 🪙")


async def cleanup_game(game: Game) -> None:
    if not SHUTTING_DOWN:
        conn.execute("DELETE FROM active_games WHERE chat_id = ?", (game.chat_id,))
        conn.commit()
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
    conn.execute("INSERT OR IGNORE INTO users (user_id, name, joined_at) VALUES (?, ?, ?)", (u.id, u.full_name, int(time.time())))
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
    "/backup: bazaning zaxira nusxasini olish (har kuni avtomatik ham yuboriladi)\n"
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


# ======================= ZAXIRA VA XATOLAR =======================
def make_backup() -> Path:
    tmp = Path(tempfile.gettempdir()) / f"mafia_backup_{datetime.now().strftime('%Y%m%d_%H%M')}.db"
    dst = sqlite3.connect(tmp)
    conn.backup(dst)
    dst.close()
    return tmp


async def send_backup(chat_id: int) -> bool:
    path = make_backup()
    try:
        await bot.send_document(chat_id, FSInputFile(path), caption="💾 Baza zaxira nusxasi")
        return True
    except Exception:
        log.exception("Zaxira yuborilmadi")
        return False
    finally:
        path.unlink(missing_ok=True)


@admin_router.message(Command("backup"))
async def adm_backup(message: Message):
    ok = await send_backup(message.chat.id)
    if not ok:
        await message.answer("❌ Zaxira nusxasini yuborib bo'lmadi.")


async def backup_loop() -> None:
    while True:
        await asyncio.sleep(24 * 3600)
        for aid in ADMIN_IDS:
            await send_backup(aid)


_last_error = {"t": 0.0}


@dp.errors()
async def on_error(event: ErrorEvent):
    log.error("Handler xatosi: %r", event.exception, exc_info=event.exception)
    now = time.time()
    if now - _last_error["t"] > 30:
        _last_error["t"] = now
        await notify_admins(f"⚠️ Bot xatosi:\n<code>{esc(repr(event.exception)[:600])}</code>")
    return True


# ======================= ISHGA TUSHIRISH =======================
async def main() -> None:
    global BOT_USERNAME, SHUTTING_DOWN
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
            BotCommand(command="bonus", description="Kunlik bonus"),
            BotCommand(command="badge", description="Belgilarim"),
            BotCommand(command="achievements", description="Yutuqlar"),
            BotCommand(command="weekly", description="Haftalik reyting"),
            BotCommand(command="grouptop", description="Guruh reytingi"),
            BotCommand(command="gift", description="Sovg'a yuborish"),
            BotCommand(command="ref", description="Do'st taklif qilish"),
            BotCommand(command="top", description="Reyting"),
            BotCommand(command="help", description="Qo'llanma"),
        ]
    )
    await bot.delete_webhook(drop_pending_updates=True)
    log.info("Bot @%s ishga tushdi. Adminlar: %s", BOT_USERNAME, sorted(ADMIN_IDS) or "yo'q (ADMIN_ID sozlanmagan)")
    await restore_games()
    bg = [asyncio.create_task(weekly_loop()), asyncio.create_task(backup_loop())]
    try:
        await dp.start_polling(bot)
    finally:
        SHUTTING_DOWN = True
        for t in bg:
            t.cancel()
        tasks = [g.task for g in list(games.values()) if g.task and not g.task.done()]
        for t in tasks:
            t.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
