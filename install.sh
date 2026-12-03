#!/usr/bin/env bash
# =============================================================
#  Elysium VPN — установщик
#  Запуск на сервере (Ubuntu 22.04/24.04, под root):
#    bash <(curl -fsSL https://raw.githubusercontent.com/7vvwfbvwkh-art/elysiumvpn/main/install.sh)
# =============================================================
set -Eeuo pipefail

REPO_URL="https://github.com/7vvwfbvwkh-art/elysiumvpn.git"
APP_DIR="/opt/elysiumvpn"
XUI_BIN="/usr/local/x-ui/x-ui"
XUI_INSTALLER="https://raw.githubusercontent.com/MHSanaei/3x-ui/master/install.sh"
INFO_FILE="/root/elysiumvpn-info.txt"
HTTPS_PORT=8443
REALITY_TARGET="www.microsoft.com"

R='\033[0;31m'; G='\033[0;32m'; Y='\033[1;33m'; C='\033[0;36m'; B='\033[1m'; N='\033[0m'
say()  { echo -e "${C}➜${N} $*"; }
ok()   { echo -e "${G}✓${N} $*"; }
warn() { echo -e "${Y}!${N} $*"; }
die()  { echo -e "\n${R}✗ $*${N}\n" >&2; exit 1; }
ask()  { local v; read -rp "$(echo -e "${Y}?${N} $1 ")" v </dev/tty; printf '%s' "$v"; }
trap 'echo -e "\n${R}✗ Что-то пошло не так (строка $LINENO). Сделайте скриншот и пришлите — разберёмся.${N}"' ERR

banner() {
  clear || true
  echo -e "${B}${C}"
  echo "  ███████╗██╗  ██╗   ██╗███████╗██╗██╗   ██╗███╗   ███╗"
  echo "  ██╔════╝██║  ╚██╗ ██╔╝██╔════╝██║██║   ██║████╗ ████║"
  echo "  █████╗  ██║   ╚████╔╝ ███████╗██║██║   ██║██╔████╔██║"
  echo "  ██╔══╝  ██║    ╚██╔╝  ╚════██║██║██║   ██║██║╚██╔╝██║"
  echo "  ███████╗███████╗██║   ███████║██║╚██████╔╝██║ ╚═╝ ██║"
  echo "  ╚══════╝╚══════╝╚═╝   ╚══════╝╚═╝ ╚═════╝ ╚═╝     ╚═╝  VPN"
  echo -e "${N}"
}

# ---------------- проверки и база ----------------
check_system() {
  [[ $EUID -eq 0 ]] || die "Запустите от root (в Termius обычно уже root)."
  . /etc/os-release
  [[ "$ID" == "ubuntu" || "$ID" == "debian" ]] || die "Нужна Ubuntu 22.04/24.04 (у вас: $PRETTY_NAME)."
}

install_base() {
  say "Обновляю систему и ставлю нужные пакеты (1–3 минуты)…"
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq >/dev/null
  apt-get install -y -qq curl git python3 openssl ca-certificates >/dev/null
  ok "Пакеты установлены"
}

install_docker() {
  if command -v docker >/dev/null && docker compose version >/dev/null 2>&1; then
    ok "Docker уже установлен"; return
  fi
  say "Устанавливаю Docker…"
  curl -fsSL https://get.docker.com | sh >/tmp/docker-install.log 2>&1 || die "Docker не установился (лог: /tmp/docker-install.log)"
  ok "Docker установлен"
}

public_ip() {
  curl -4 -fsS --max-time 10 https://api.ipify.org 2>/dev/null || curl -4 -fsS --max-time 10 https://ifconfig.me 2>/dev/null || true
}

rand_hex() { openssl rand -hex "$1"; }

open_ports() {
  if command -v ufw >/dev/null && ufw status 2>/dev/null | grep -q "Status: active"; then
    for p in "$@"; do ufw allow "$p"/tcp >/dev/null; done
    ok "Открыл порты в фаерволе: $*"
  fi
}

# ---------------- вопросы ----------------
COUNTRIES=(
  "nl|🇳🇱|Нидерланды" "de|🇩🇪|Германия" "fi|🇫🇮|Финляндия" "se|🇸🇪|Швеция" "pl|🇵🇱|Польша"
  "fr|🇫🇷|Франция" "gb|🇬🇧|Великобритания" "us|🇺🇸|США" "tr|🇹🇷|Турция" "kz|🇰🇿|Казахстан"
  "jp|🇯🇵|Япония" "ru|🇷🇺|Россия" "sg|🇸🇬|Сингапур" "ae|🇦🇪|ОАЭ"
)

choose_country() {
  local detected def="" i=1 entry ans
  detected=$(curl -fsS --max-time 8 https://ipinfo.io/country 2>/dev/null | tr -d '[:space:]' | tr '[:upper:]' '[:lower:]' || true)
  echo -e "\n${B}В какой стране этот сервер?${N}"
  for entry in "${COUNTRIES[@]}"; do
    IFS='|' read -r c f n <<<"$entry"
    [[ "$c" == "$detected" ]] && def=$i
    echo "  $i) $f $n"
    i=$((i + 1))
  done
  echo "  0) Другая"
  if [[ -n "$def" ]]; then
    ans=$(ask "Номер (Enter — определилось автоматически: $def):"); ans=${ans:-$def}
  else
    ans=$(ask "Номер:")
  fi
  if [[ "$ans" =~ ^[0-9]+$ ]] && (( ans >= 1 && ans <= ${#COUNTRIES[@]} )); then
    IFS='|' read -r COUNTRY_CODE COUNTRY_FLAG COUNTRY_NAME <<<"${COUNTRIES[$((ans - 1))]}"
  else
    COUNTRY_NAME=$(ask "Название страны (например, Япония):")
    COUNTRY_CODE=$(ask "Код из 2 латинских букв (например, jp):" | tr '[:upper:]' '[:lower:]')
    [[ "$COUNTRY_CODE" =~ ^[a-z]{2,8}$ ]] || die "Код должен быть латиницей, например jp"
    COUNTRY_FLAG=$(python3 -c 'import sys; c=sys.argv[1]
print("".join(chr(0x1F1E6 + ord(x) - 97) for x in c) if len(c) == 2 else "🌐")' "$COUNTRY_CODE")
  fi
  ok "Страна: $COUNTRY_FLAG $COUNTRY_NAME"
}

ask_bot() {
  local resp
  while true; do
    BOT_TOKEN=$(ask "Токен бота от @BotFather:" | tr -d '[:space:]')
    if [[ ! "$BOT_TOKEN" =~ ^[0-9]+:[A-Za-z0-9_-]{30,}$ ]]; then
      warn "Не похоже на токен. Он выглядит так: 1234567890:AAH…"; continue
    fi
    resp=$(curl -fsS --max-time 15 "https://api.telegram.org/bot${BOT_TOKEN}/getMe" 2>/dev/null || true)
    BOT_USERNAME=$(printf '%s' "$resp" | python3 -c 'import sys,json
try: print(json.load(sys.stdin)["result"]["username"])
except Exception: pass' || true)
    if [[ -n "$BOT_USERNAME" ]]; then ok "Бот найден: @$BOT_USERNAME"; break; fi
    warn "Telegram не принял токен. Скопируйте его из @BotFather ещё раз."
  done
  while true; do
    ADMIN_ID=$(ask "Ваш Telegram ID (число от @userinfobot):" | tr -d '[:space:]')
    [[ "$ADMIN_ID" =~ ^[0-9]{5,15}$ ]] && break
    warn "ID — это только цифры, например 123456789"
  done
}

ask_domain() {
  local d dd_token resolved
  while true; do
    d=$(ask "Ваш домен (например, elysium.duckdns.org или просто elysium):" | tr -d '[:space:]' | tr '[:upper:]' '[:lower:]')
    d=${d#https://}; d=${d#http://}; d=${d%%/*}
    [[ "$d" != *.* && -n "$d" ]] && d="$d.duckdns.org"
    [[ "$d" =~ ^[a-z0-9.-]+\.[a-z]{2,}$ ]] && break
    warn "Не похоже на домен, попробуйте ещё раз"
  done
  DOMAIN=$d

  if [[ "$DOMAIN" == *.duckdns.org ]]; then
    dd_token=$(ask "Token со страницы duckdns.org (вверху, длинный) — я сам привяжу IP. Enter — пропустить:" | tr -d '[:space:]')
    if [[ -n "$dd_token" ]]; then
      if [[ "$(curl -fsS --max-time 15 "https://www.duckdns.org/update?domains=${DOMAIN%.duckdns.org}&token=${dd_token}&ip=${SERVER_IP}" || true)" == "OK" ]]; then
        ok "Домен $DOMAIN привязан к $SERVER_IP"; sleep 5
      else
        warn "DuckDNS не принял token — привяжите IP вручную на сайте"
      fi
    fi
  fi

  for _ in 1 2 3 4 5; do
    resolved=$(getent ahostsv4 "$DOMAIN" 2>/dev/null | awk 'NR==1{print $1}' || true)
    if [[ "$resolved" == "$SERVER_IP" ]]; then ok "Домен $DOMAIN указывает на этот сервер"; return; fi
    warn "Домен $DOMAIN сейчас указывает на '${resolved:-никуда}', а нужно на $SERVER_IP."
    echo "   Откройте duckdns.org, впишите в поле current ip: ${SERVER_IP} и нажмите update ip."
    ask "Сделали? Нажмите Enter (подожду минуту, пока обновится)…" >/dev/null
    sleep 20
  done
  warn "Домен так и не обновился — продолжаю, но мини-приложение заработает только когда домен будет указывать на $SERVER_IP."
}

# ---------------- 3x-ui ----------------
install_xui() {
  if [[ -x "$XUI_BIN" ]]; then ok "Панель 3x-ui уже установлена"; return; fi
  say "Устанавливаю VPN-панель 3x-ui (1–2 минуты)…"
  XUI_NONINTERACTIVE=1 XUI_SSL_MODE=none XUI_DB_TYPE=sqlite \
  XUI_USERNAME="$PANEL_USER" XUI_PASSWORD="$PANEL_PASS" XUI_WEB_BASE_PATH="$PANEL_PATH" \
    bash <(curl -fsSL "$XUI_INSTALLER") </dev/null >/tmp/xui-install.log 2>&1 || true
  [[ -x "$XUI_BIN" ]] || die "Панель не установилась (лог: /tmp/xui-install.log)"
  ok "Панель установлена"
}

# $1 = local|public
configure_panel() {
  "$XUI_BIN" setting -username "$PANEL_USER" -password "$PANEL_PASS" \
    -webBasePath "$PANEL_PATH" -port "$PANEL_PORT" >/dev/null 2>&1
  if [[ "$1" == "local" ]]; then
    "$XUI_BIN" setting -listenIP 127.0.0.1 >/dev/null 2>&1
    PANEL_BASE="http://127.0.0.1:${PANEL_PORT}/${PANEL_PATH}"
  else
    # самоподписанный сертификат: токен между серверами идёт по HTTPS
    mkdir -p /etc/x-ui
    openssl req -x509 -newkey rsa:2048 -nodes -days 3650 -subj "/CN=elysiumvpn" \
      -keyout /etc/x-ui/elysium.key -out /etc/x-ui/elysium.crt >/dev/null 2>&1
    "$XUI_BIN" setting -webCert /etc/x-ui/elysium.crt -webCertKey /etc/x-ui/elysium.key >/dev/null 2>&1
    PANEL_BASE="https://127.0.0.1:${PANEL_PORT}/${PANEL_PATH}"
  fi
  API_TOKEN=$("$XUI_BIN" setting -getApiToken -tokenName elysiumvpn -tokenScope admin 2>/dev/null \
    | awk '/apiToken:/{print $2}' | tail -n1)
  [[ -n "$API_TOKEN" ]] || die "Не удалось получить API-токен панели"
  systemctl restart x-ui
  for _ in $(seq 1 30); do
    api GET /panel/api/inbounds/list >/dev/null 2>&1 && { ok "Панель настроена"; return; }
    sleep 2
  done
  die "Панель не отвечает после перезапуска (systemctl status x-ui)"
}

api() { # api METHOD PATH [JSON]
  local args=(-fsS -k --max-time 25 -X "$1" -H "Authorization: Bearer ${API_TOKEN}" -H "Accept: application/json")
  [[ -n "${3:-}" ]] && args+=(-H "Content-Type: application/json" --data "$3")
  curl "${args[@]}" "${PANEL_BASE}$2"
}

create_inbound() {
  INBOUND_ID=$(api GET /panel/api/inbounds/list | python3 -c '
import sys, json
d = json.load(sys.stdin)
for i in d.get("obj") or []:
    if i.get("port") == 443 and i.get("protocol") == "vless":
        print(i["id"]); break')
  if [[ -n "$INBOUND_ID" ]]; then ok "VPN-подключение на порту 443 уже есть (ID $INBOUND_ID)"; return; fi

  say "Создаю VPN-подключение VLESS Reality…"
  local keys body resp
  keys=$(api GET /panel/api/server/getNewX25519Cert)
  body=$(KEYS="$keys" SID="$(rand_hex 4)" UUID="$(cat /proc/sys/kernel/random/uuid)" SUB="$(rand_hex 8)" \
         TARGET="$REALITY_TARGET" python3 -c '
import json, os
k = json.loads(os.environ["KEYS"])["obj"]
t = os.environ["TARGET"]
print(json.dumps({
  "remark": "Elysium", "enable": True, "listen": "", "port": 443, "protocol": "vless",
  "up": 0, "down": 0, "total": 0, "expiryTime": 0, "tag": "inbound-443",
  "settings": {"clients": [{
      "id": os.environ["UUID"], "flow": "xtls-rprx-vision", "email": "elysium-default",
      "limitIp": 0, "totalGB": 0, "expiryTime": 0, "enable": True, "tgId": 0,
      "subId": os.environ["SUB"], "comment": "служебный", "reset": 0}],
    "decryption": "none", "fallbacks": []},
  "streamSettings": {"network": "tcp", "security": "reality", "externalProxy": [],
    "realitySettings": {"show": False, "xver": 0, "target": t + ":443",
      "serverNames": [t], "privateKey": k["privateKey"],
      "minClientVer": "", "maxClientVer": "", "maxTimediff": 0,
      "shortIds": [os.environ["SID"]],
      "settings": {"publicKey": k["publicKey"], "fingerprint": "chrome", "serverName": "", "spiderX": "/"}},
    "tcpSettings": {"acceptProxyProtocol": False, "header": {"type": "none"}}},
  "sniffing": {"enabled": True, "destOverride": ["http", "tls", "quic"], "metadataOnly": False, "routeOnly": False}
}))')
  resp=$(api POST /panel/api/inbounds/add "$body") || die "Панель не создала подключение"
  INBOUND_ID=$(printf '%s' "$resp" | python3 -c '
import sys, json
d = json.load(sys.stdin)
if not d.get("success"): sys.exit("Панель ответила: %s" % d.get("msg"))
print(d["obj"]["id"])') || die "Не удалось создать подключение (ответ панели выше)"
  ok "VPN-подключение создано (ID $INBOUND_ID)"
}

# ---------------- бот ----------------
fetch_app() {
  if [[ -d "$APP_DIR/.git" ]]; then
    git -C "$APP_DIR" pull -q --ff-only || warn "Не удалось обновить код, использую текущий"
  else
    git clone -q "$REPO_URL" "$APP_DIR" || die "Не удалось скачать бота с GitHub"
  fi
}

# добавляет/заменяет сервер в servers.json; аргумент — JSON одного сервера
upsert_server() {
  ENTRY="$1" FILE="$APP_DIR/servers.json" python3 -c '
import json, os
f = os.environ["FILE"]; e = json.loads(os.environ["ENTRY"])
try: data = json.load(open(f, encoding="utf-8"))
except Exception: data = []
data = [s for s in data if s.get("code") != e["code"]] + [e]
json.dump(data, open(f, "w", encoding="utf-8"), ensure_ascii=False, indent=2)'
  chmod 600 "$APP_DIR/servers.json"
}

server_entry() { # code flag name panel_url token inbound host verify
  python3 -c 'import json,sys; a=sys.argv[1:]
print(json.dumps({"code":a[0],"flag":a[1],"name":a[2],"panel_url":a[3],"api_token":a[4],
  "inbound_id":int(a[5]),"host":a[6],"verify_ssl":False}, ensure_ascii=False))' "$@"
}

start_bot() {
  say "Собираю и запускаю бота (2–4 минуты)…"
  (cd "$APP_DIR" && docker compose up -d --build >/tmp/elysium-build.log 2>&1) \
    || die "Бот не запустился (лог: /tmp/elysium-build.log)"
  say "Жду HTTPS-сертификат для $DOMAIN…"
  for _ in $(seq 1 36); do
    if curl -fsS --max-time 5 --resolve "${DOMAIN}:${HTTPS_PORT}:127.0.0.1" \
         "https://${DOMAIN}:${HTTPS_PORT}/health" >/dev/null 2>&1; then
      ok "Мини-приложение работает: https://${DOMAIN}:${HTTPS_PORT}/"; return
    fi
    sleep 5
  done
  warn "Сертификат пока не получен. Проверьте домен и подождите 5 минут: cd $APP_DIR && docker compose logs caddy"
}

enable_autoupdate() {
  chmod +x "$APP_DIR/update.sh"
  printf '%s\n' "# Elysium VPN: проверка обновлений каждые 5 минут" \
    "*/5 * * * * root bash $APP_DIR/update.sh" >/etc/cron.d/elysiumvpn-update
  chmod 644 /etc/cron.d/elysiumvpn-update
  ok "Автообновление включено: изменения из GitHub применяются сами (лог: /var/log/elysiumvpn-update.log)"
}

# ================= режимы =================
mode_main() {
  echo -e "\n${B}Установка основного сервера: VPN + бот${N}\n"
  SERVER_IP=$(public_ip); [[ -n "$SERVER_IP" ]] || die "Не удалось узнать IP сервера"
  ok "IP сервера: $SERVER_IP"
  ask_bot
  ask_domain
  choose_country

  PANEL_USER="admin$(rand_hex 2)"; PANEL_PASS="$(rand_hex 8)"; PANEL_PATH="$(rand_hex 9)"
  PANEL_PORT=$(shuf -i 20000-60000 -n 1)

  install_base
  install_docker
  install_xui
  configure_panel local
  create_inbound
  open_ports 80 443 "$HTTPS_PORT"

  fetch_app
  cat >"$APP_DIR/.env" <<EOF
BOT_TOKEN=$BOT_TOKEN
ADMIN_IDS=$ADMIN_ID
DOMAIN=$DOMAIN
HTTPS_PORT=$HTTPS_PORT
WEBAPP_URL=https://$DOMAIN:$HTTPS_PORT/
PANEL_PATH=$PANEL_PATH
PANEL_PORT=$PANEL_PORT
TRAFFIC_LIMIT_GB=0
IP_LIMIT=0
DEFAULT_DAYS=30
STARS_MONTH=0
STARS_YEAR=0
EOF
  chmod 600 "$APP_DIR/.env"
  upsert_server "$(server_entry "$COUNTRY_CODE" "$COUNTRY_FLAG" "$COUNTRY_NAME" \
    "http://127.0.0.1:$PANEL_PORT/$PANEL_PATH" "$API_TOKEN" "$INBOUND_ID" "$SERVER_IP")"
  start_bot
  enable_autoupdate

  cat >"$INFO_FILE" <<EOF
Elysium VPN — данные основного сервера
Бот:            https://t.me/$BOT_USERNAME
Мини-приложение: https://$DOMAIN:$HTTPS_PORT/
Панель 3x-ui:   https://$DOMAIN:$HTTPS_PORT/$PANEL_PATH/
Логин панели:   $PANEL_USER
Пароль панели:  $PANEL_PASS
EOF
  chmod 600 "$INFO_FILE"

  echo -e "\n${G}${B}════════════ ГОТОВО ════════════${N}"
  echo -e "Откройте бота:  ${B}https://t.me/$BOT_USERNAME${N} → /start"
  echo -e "Панель 3x-ui:   https://$DOMAIN:$HTTPS_PORT/$PANEL_PATH/"
  echo -e "Логин / пароль: ${B}$PANEL_USER${N} / ${B}$PANEL_PASS${N}"
  echo -e "${Y}Сделайте скриншот этого экрана!${N} (всё сохранено в $INFO_FILE)"
  echo -e "Чтобы добавить страну: запустите установщик на новом сервере и выберите пункт 2.\n"
}

mode_node() {
  echo -e "\n${B}Подготовка сервера для новой страны${N}\n"
  SERVER_IP=$(public_ip); [[ -n "$SERVER_IP" ]] || die "Не удалось узнать IP сервера"
  choose_country
  PANEL_USER="admin$(rand_hex 2)"; PANEL_PASS="$(rand_hex 8)"; PANEL_PATH="$(rand_hex 9)"
  PANEL_PORT=$(shuf -i 20000-60000 -n 1)

  install_base
  install_xui
  configure_panel public
  create_inbound
  open_ports 443 "$PANEL_PORT"

  local code
  code=$(server_entry "$COUNTRY_CODE" "$COUNTRY_FLAG" "$COUNTRY_NAME" \
    "https://$SERVER_IP:$PANEL_PORT/$PANEL_PATH" "$API_TOKEN" "$INBOUND_ID" "$SERVER_IP" | base64 -w0)
  cat >"$INFO_FILE" <<EOF
Elysium VPN — сервер $COUNTRY_NAME
Панель 3x-ui:  https://$SERVER_IP:$PANEL_PORT/$PANEL_PATH/  (браузер предупредит о сертификате — это нормально)
Логин/пароль:  $PANEL_USER / $PANEL_PASS
Код для основного сервера:
$code
EOF
  chmod 600 "$INFO_FILE"
  echo -e "\n${G}${B}════════════ СЕРВЕР ГОТОВ ════════════${N}"
  echo -e "Скопируйте код ниже целиком (одна длинная строка):\n"
  echo "$code"
  echo -e "\nДальше: на ${B}основном${N} сервере запустите установщик и выберите пункт 3."
  echo -e "Код также сохранён в $INFO_FILE (команда: cat $INFO_FILE)\n"
}

mode_add() {
  [[ -f "$APP_DIR/.env" ]] || die "Это не основной сервер: сначала установите бота (пункт 1)."
  local code entry url token id
  code=$(ask "Вставьте код с нового сервера:" | tr -d '[:space:]')
  entry=$(printf '%s' "$code" | base64 -d 2>/dev/null) || die "Код повреждён — скопируйте его целиком"
  read -r url token id < <(printf '%s' "$entry" | python3 -c '
import sys, json; e = json.load(sys.stdin); print(e["panel_url"], e["api_token"], e["inbound_id"])') \
    || die "Код повреждён — скопируйте его целиком"
  say "Проверяю связь с новым сервером…"
  curl -fsS -k --max-time 15 -H "Authorization: Bearer $token" "$url/panel/api/inbounds/get/$id" \
    | grep -q '"success":true' || die "Нет связи с панелью нового сервера. Проверьте, что он включён."
  upsert_server "$entry"
  (cd "$APP_DIR" && docker compose restart bot >/dev/null)
  ok "Страна добавлена! Откройте мини-приложение — она уже в списке."
}

set_env() { # set_env KEY VALUE — заменить или добавить строку в .env
  KEY="$1" VAL="$2" FILE="$APP_DIR/.env" python3 -c '
import os, re
f, k, v = os.environ["FILE"], os.environ["KEY"], os.environ["VAL"]
lines = open(f, encoding="utf-8").read().splitlines()
lines = [l for l in lines if not re.match(r"\s*#?\s*" + re.escape(k) + r"=", l)] + [k + "=" + v]
open(f, "w", encoding="utf-8").write("\n".join(lines) + "\n")'
}

mode_club() {
  [[ -f "$APP_DIR/.env" ]] || die "Сначала установите бота (пункт 1)."
  echo -e "\n${B}Подключение клуба знакомств Elysium${N}"
  echo "Участники клуба с Premium+ будут получать VPN автоматически, без заявки."
  local url bot key vpnbot token code
  url=$(ask "Адрес клуба (например, https://elysium.имя.workers.dev):" | tr -d '[:space:]')
  url=${url%/}; [[ "$url" == https://* ]] || url="https://$url"
  bot=$(ask "Username бота клуба (например, @elysium_club_bot):" | tr -d '[:space:]' | sed -E 's#^(https?://)?(t\.me/|telegram\.me/)?@?##; s#/+$##')
  key=$(grep -E '^CLUB_KEY=' "$APP_DIR/.env" | cut -d= -f2- || true)
  [[ ${#key} -ge 24 ]] || key=$(rand_hex 24)
  token=$(grep -E '^BOT_TOKEN=' "$APP_DIR/.env" | cut -d= -f2-)
  vpnbot=$(curl -fsS --max-time 10 "https://api.telegram.org/bot${token}/getMe" 2>/dev/null | python3 -c 'import sys,json
try: print(json.load(sys.stdin)["result"]["username"])
except Exception: pass' || true)
  set_env CLUB_URL "$url"; set_env CLUB_KEY "$key"; set_env CLUB_BOT "$bot"
  echo -e "\n${B}Теперь в Cloudflare${N} (dash.cloudflare.com → Workers & Pages → ваш воркер клуба → Settings → Variables and Secrets):"
  echo -e "  1) Add → тип ${B}Secret${N}, имя ${B}VPN_PARTNER_KEY${N}, значение:"
  echo -e "     ${G}${key}${N}"
  echo -e "  2) Add → тип ${B}Text${N}, имя ${B}VPN_BOT_USERNAME${N}, значение: ${G}${vpnbot:-username_вашего_VPN_бота}${N}"
  echo "  3) Deploy (сохранить)."
  ask "Когда сохраните — нажмите Enter, я проверю связь…" >/dev/null
  for _ in 1 2 3; do
    code=$(curl -s -o /tmp/club-check.json -w '%{http_code}' --max-time 15 -H "Authorization: Bearer $key" "$url/api/partner/vpn?tg_id=1" || true)
    if [[ "$code" == "200" ]] && grep -q plus_until /tmp/club-check.json; then
      (cd "$APP_DIR" && docker compose up -d >/dev/null 2>&1)
      ok "Клуб подключён! Участники с Premium+ получают VPN автоматически."; return
    fi
    warn "Клуб ответил: ${code:-нет ответа}. Проверьте, что залили новую версию клуба и сохранили VPN_PARTNER_KEY."
    ask "Исправили? Enter — проверить ещё раз…" >/dev/null
  done
  (cd "$APP_DIR" && docker compose up -d >/dev/null 2>&1)
  warn "Связи пока нет. Настройки сохранены — когда исправите, запустите пункт 5 ещё раз."
}

mode_update() {
  [[ -d "$APP_DIR/.git" ]] || die "Бот ещё не установлен (пункт 1)."
  say "Обновляю бота…"
  fetch_app
  (cd "$APP_DIR" && docker compose up -d --build >/tmp/elysium-build.log 2>&1) || die "Ошибка (лог: /tmp/elysium-build.log)"
  ok "Бот обновлён"
  enable_autoupdate
}

main() {
  banner
  check_system
  echo -e "${B}Что делаем?${N}"
  echo "  1) Установить основной сервер (VPN + бот)  ← начните с этого"
  echo "  2) Подготовить сервер для ещё одной страны"
  echo "  3) Добавить страну на основной сервер (вставить код)"
  echo "  4) Обновить бота"
  echo "  5) Подключить клуб знакомств Elysium (VPN для Premium+)"
  case "$(ask "Номер:")" in
    1) mode_main ;;
    2) mode_node ;;
    3) mode_add ;;
    4) mode_update ;;
    5) mode_club ;;
    *) die "Нужно ввести цифру от 1 до 5" ;;
  esac
}

main "$@"
