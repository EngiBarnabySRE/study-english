"""Foreground, chat-only launch. Nothing listens on a public port."""
import asyncio
from getpass import getpass
import logging
from pathlib import Path
import sys

from aiogram.exceptions import TelegramNetworkError, TelegramUnauthorizedError
from aiogram.utils.token import TokenValidationError

from .main import ROOT, Profiles, Settings
from .telegram import serve_bot


async def run(username, token, root):
    cfg = Settings(root, token, "", frozenset())
    store = Profiles(cfg)
    try:
        await serve_bot(cfg, store, local_username=username)
    finally:
        await store.close()


def main():
    if not sys.stdin.isatty():
        raise SystemExit("Открой интерактивный терминал для скрытого ввода.")
    root = ROOT / "data"
    if not (root / "seed.apkg").is_file():
        raise SystemExit("Помести начальную колоду в data/seed.apkg.")
    print("Репетитор · Английский\n")
    username = input("Имя бота без @ [engi_tutor_bot] — ").strip().lstrip("@") or "engi_tutor_bot"
    token = getpass("Вставь новый токен из BotFather и нажми Enter. Символы скрыты. ").strip()
    if not token:
        return
    logging.disable(logging.CRITICAL)
    try:
        asyncio.run(run(username, token, root))
    except (TokenValidationError, TelegramUnauthorizedError):
        print("Telegram не принял токен. Проверь его в BotFather.")
    except TelegramNetworkError:
        print("Нет соединения с Telegram. Проверь подключение и запусти снова.")
    except KeyboardInterrupt:
        pass
    except Exception as error:
        print("Запуск прерван. Проверь имя бота, доступ к Telegram и отсутствие другого обработчика.")
        print("Тип ошибки", type(error).__name__)
    finally:
        token = ""


if __name__ == "__main__":
    main()
