import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent


@dataclass
class Server:
    code: str            # короткий код: nl, de, fi ...
    name: str            # название для пользователей: «Нидерланды»
    flag: str            # эмодзи-флаг
    panel_url: str       # адрес панели 3x-ui вместе с webBasePath
    api_token: str       # API-токен панели (x-ui setting -getApiToken)
    inbound_id: int      # ID VLESS-подключения в панели
    host: str            # IP или домен сервера, который попадёт в ключ
    verify_ssl: bool = False


@dataclass
class Settings:
    bot_token: str
    admin_ids: set[int]
    webapp_url: str
    web_host: str
    web_port: int
    db_path: str
    traffic_limit_gb: int
    ip_limit: int
    servers: list[Server] = field(default_factory=list)
    default_days: int = 30        # срок Premium при одобрении заявки (0 = навсегда)
    stars_month: int = 0          # цена 30 дней в Telegram Stars (0 = оплата выключена)
    stars_year: int = 0           # цена 365 дней в Telegram Stars
    club_url: str = ""            # клуб знакомств Elysium: адрес (https://….workers.dev)
    club_key: str = ""            # общий секрет с клубом (VPN_PARTNER_KEY в Cloudflare)
    club_bot: str = ""            # @username бота клуба — для кнопки «Оформить Premium+»


def _require(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"Не задана переменная {name} — заполните файл .env (пример в .env.example)")
    return value


def load_settings() -> Settings:
    load_dotenv(BASE_DIR / ".env")

    servers_path = Path(os.getenv("SERVERS_FILE", str(BASE_DIR / "servers.json")))
    if not servers_path.exists():
        raise RuntimeError(f"Нет файла {servers_path} — скопируйте servers.example.json в servers.json и заполните")

    servers: list[Server] = []
    for item in json.loads(servers_path.read_text(encoding="utf-8")):
        servers.append(Server(
            code=str(item["code"]).strip().lower(),
            name=item["name"],
            flag=item.get("flag", ""),
            panel_url=item["panel_url"].rstrip("/"),
            api_token=item["api_token"],
            inbound_id=int(item["inbound_id"]),
            host=item["host"],
            verify_ssl=bool(item.get("verify_ssl", False)),
        ))
    if not servers:
        raise RuntimeError("В servers.json нет ни одного сервера")
    codes = [s.code for s in servers]
    if len(codes) != len(set(codes)):
        raise RuntimeError("В servers.json повторяются коды серверов (поле code)")

    admin_ids = {int(x) for x in _require("ADMIN_IDS").replace(" ", "").split(",") if x}

    return Settings(
        bot_token=_require("BOT_TOKEN"),
        admin_ids=admin_ids,
        webapp_url=_require("WEBAPP_URL").rstrip("/") + "/",
        web_host=os.getenv("WEB_HOST", "0.0.0.0"),
        web_port=int(os.getenv("WEB_PORT", "8080")),
        db_path=os.getenv("DB_PATH", str(BASE_DIR / "data" / "bot.db")),
        traffic_limit_gb=int(os.getenv("TRAFFIC_LIMIT_GB", "0")),
        ip_limit=int(os.getenv("IP_LIMIT", "0")),
        servers=servers,
        default_days=int(os.getenv("DEFAULT_DAYS", "30")),
        stars_month=int(os.getenv("STARS_MONTH", "0")),
        stars_year=int(os.getenv("STARS_YEAR", "0")),
        club_url=os.getenv("CLUB_URL", "").strip().rstrip("/"),
        club_key=os.getenv("CLUB_KEY", "").strip(),
        club_bot=re.sub(r"^(https?://)?(t\.me/|telegram\.me/)?@?", "", os.getenv("CLUB_BOT", "").strip()).strip("/"),
    )
