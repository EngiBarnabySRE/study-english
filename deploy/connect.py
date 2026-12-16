"""Interactive root-only utility for the systemd deployment. Run over ssh -t."""
import getpass
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen
import warnings

CONFIG = Path("/etc/study-english")
TOKEN = CONFIG / "token"
ROOT = Path("/opt/study-english")


def get(url):
    with urlopen(url, timeout=10) as response:
        return json.load(response)


def telegram(token, method):
    result = get(f"https://api.telegram.org/bot{token}/{method}")
    if not result.get("ok"):
        raise ValueError()
    return result["result"]


def replace_secret(token):
    with tempfile.NamedTemporaryFile("w", dir=CONFIG, delete=False) as pending:
        try:
            pending.write(token)
            pending.flush()
            os.fsync(pending.fileno())
            os.replace(pending.name, TOKEN)
        finally:
            Path(pending.name).unlink(missing_ok=True)


def main():
    if not sys.stdin.isatty() or not sys.stdout.isatty() or os.geteuid() != 0:
        raise SystemExit("Нужен интерактивный SSH-терминал администратора.")
    warnings.simplefilter("error", getpass.GetPassWarning)
    os.umask(0o077)
    conf = dict(line.split("=", 1) for line in (CONFIG / "app.env").read_text().splitlines() if line)
    username = conf["BOT_USERNAME"]
    print(f"Репетитор · Английский    @{username}\n")
    current = TOKEN.read_text().strip()
    if current:
        print("Чтобы проверить сохранённый токен, нажми Enter.")
    else:
        print("В BotFather отзови старый токен кнопкой Revoke и скопируй новый.")
    entered = getpass.getpass("Вставь новый токен и нажми Enter. Ввод скрыт. ").strip()
    value = entered or current
    if not value:
        raise SystemExit("Настройки не изменены.")
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]{20,}", value):
        raise SystemExit("Формат токена не подходит. Запусти подключение заново.")
    try:
        me = telegram(value, "getMe")
        hook = telegram(value, "getWebhookInfo")
    except Exception:
        raise SystemExit("Не удалось проверить токен в Telegram. Настройки не изменены.") from None
    if me.get("username", "").lower() != username.lower() or not me.get("is_bot"):
        raise SystemExit("Токен относится к другому боту. Настройки не изменены.")
    if hook.get("url"):
        raise SystemExit("У бота уже есть webhook. Настройки не изменены.")
    if entered:
        replace_secret(value)
        subprocess.run(["systemctl", "restart", "study-english.service"], check=True)
    print("Проверяю подключение к Telegram…")
    for _ in range(35):
        time.sleep(1)
        try:
            if get("http://127.0.0.1:8781/api/health").get("bot"):
                menu = telegram(value, "getChatMenuButton")
                if menu.get("web_app", {}).get("url") == conf["WEBAPP_URL"]:
                    break
        except Exception:
            pass
    else:
        raise SystemExit("Сервис ещё не готов. Проверь подключение к Telegram и повтори запуск.")
    if conf.get("PRIVATE_INVITES") != "1":
        print(f"Бот подключён. Открой https://t.me/{username} и нажми «Запустить».")
        return
    print(f"Меню @{username} подключено. Личные приглашения действуют 48 часов.")
    print("Открой первую ссылку сам. Вторую передай только тому, кто будет учиться.")
    print("При переходе нажми «Запустить», затем «Открыть карточки».\n")
    sys.stdout.flush()
    subprocess.run([
        "runuser", "-u", "studyenglish", "--", str(ROOT / "venv/bin/python"), "-B",
        "-m", "service.issue", username
    ], check=True, cwd=ROOT)


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        raise SystemExit("Ввод отменён.") from None
    except Exception:
        raise SystemExit("Проверь состояние сервиса study-english и запусти подключение заново.") from None
