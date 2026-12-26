import asyncio
import json
import logging
import os
import re
import shutil
import sqlite3
import time
from base64 import b64encode
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import date
from functools import partial
from hashlib import sha256
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from aiogram.utils.web_app import safe_parse_webapp_init_data
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.gzip import GZipMiddleware
from pydantic import BaseModel, Field

from . import app_content, voice
from .app_sync import Outdated, SyncError
from .cards import Conflict, StorageFull, Vocabulary
from .grammar import StalePractice
from .dashboard import stored_report
from .progress import stored_progress
from .pace import Personalizer
from .devices import Busy, Devices, Expired
from .feedback import Feedback, TooSoon
from .friends import Friends
from .invites import Invitations
from .telegram import serve_bot

ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Settings:
    root: Path
    token: str
    url: str
    users: frozenset[int]
    demo: bool = False
    daily: int = 5
    invitations: bool = False
    public: bool = False

    @classmethod
    def load(cls):
        demo = os.environ.get("DEMO_MODE") == "1"
        token = os.environ.get("BOT_TOKEN", "").strip()
        credentials = os.getenv("CREDENTIALS_DIRECTORY")
        if credentials and not token:
            token = (Path(credentials) / "bot_token").read_text().strip()
        staging = os.getenv("WAIT_FOR_TOKEN") == "1"
        invitations = os.getenv("PRIVATE_INVITES") == "1"
        public = os.getenv("PUBLIC_SIGNUP") == "1"
        url = os.environ.get("WEBAPP_URL", "").strip()
        users = frozenset(int(uid) for uid in os.environ.get("ALLOWED_IDS", "").split(",") if uid.strip())
        if demo and token:
            raise RuntimeError("Use a separate environment for the demo.")
        if sum(map(bool, [public, invitations, users, demo])) > 1:
            raise RuntimeError("Choose only one access mode.")
        if not demo and ((not token and not staging) or urlparse(url).scheme != "https" or not urlparse(url).hostname):
            raise RuntimeError("Configure BOT_TOKEN and an HTTPS WEBAPP_URL, or use DEMO_MODE=1 locally.")
        daily = int(os.getenv("DAILY_NEW", "5"))
        if not 0 <= daily <= 100:
            raise ValueError("DAILY_NEW must be between 0 and 100.")
        return cls(Path(os.getenv("DATA_DIR", ROOT / "data")).resolve(), token, url, users, demo, daily, invitations, public)


class CompressedAssets(GZipMiddleware):
    """The interface shrinks by two thirds, which matters on a phone. Recordings and answers go as they are."""

    async def __call__(self, scope, receive, send):
        packed = scope["type"] == "http" and (scope["path"] == "/" or scope["path"].startswith("/assets/"))
        await (super().__call__ if packed else self.app)(scope, receive, send)


def page_scripts(page: Path) -> str:
    """The page carries its first script inside, so one answer is enough to start. The policy allows it by hash."""
    if not page.is_file():
        return ""
    # Browsers read every line end as \n before they count the hash.
    text = page.read_bytes().replace(b"\r\n", b"\n")
    return "".join(f" 'sha256-{b64encode(sha256(code).digest()).decode()}'"
                   for code in re.findall(rb"<script>(.*?)</script>", text, re.S))


def identity(settings, raw: str, pairing=None, *, launch=False) -> int:
    if not settings.token:
        raise HTTPException(503, "Бот ещё не подключён.")
    try:
        data = safe_parse_webapp_init_data(token=settings.token, init_data=raw)
        if not data.user or not -30 <= time.time() - data.auth_date.timestamp() < 3600:
            raise ValueError()
    except (ValueError, KeyError, TypeError, OverflowError, OSError):
        raise HTTPException(401, "Открой приложение заново через меню бота.") from None
    if pairing is not None:
        if not pairing.allowed(data.user.id):
            if settings.public and launch:
                # A direct Mini App launch need not be preceded by a chat /start.
                # Only the verified Telegram user becomes a member of the public app.
                pairing.register(data.user.id)
            elif settings.public:
                raise HTTPException(403, "Нажми «Запустить» или отправь /start в личном чате с ботом.")
            else:
                raise HTTPException(403, "Сначала открой личную ссылку-приглашение в Telegram.")
    elif data.user.id not in settings.users:
        raise HTTPException(403, "Нет доступа. Узнай свой ID через /id в боте.")
    return data.user.id


class Profiles:
    """Every call runs on the same worker, including backup, undo and close."""
    max_open = 10
    def __init__(self, settings, *, loop=None):
        self.settings = settings
        self.worker = ThreadPoolExecutor(max_workers=1)
        self.personalizer = Personalizer()
        self.open = OrderedDict()
        self.saved = {}
        self.main_app_enabled = False
        self.bot_name = None
        self.friend_requests = asyncio.Queue(maxsize=256)

        def enqueue(owner, ref):
            # Notification is optional. The committed request always stays in the app.
            if not self.friend_requests.full():
                self.friend_requests.put_nowait((owner, ref))

        def notify(owner, ref):
            loop.call_soon_threadsafe(enqueue, owner, ref)

        enabled = loop is not None and settings.token and settings.url and not settings.demo
        self.friends = Friends(settings.root, settings.demo, self.open, on_request=notify if enabled else None)

    def _run(self, uid, action, *args):
        cfg = self.settings
        if action == "friends":
            return self.friends(uid, *args)
        home = cfg.root / ("demo" if cfg.demo else "profiles") / str(uid)
        if action == "progress":
            if uid in self.open:
                return self.open[uid].progress()
            return stored_progress(home / "vocabulary")
        if action == "report" and uid not in self.open:
            return stored_report(home / "vocabulary")
        if uid not in self.open:
            if cfg.public and not home.exists() and shutil.disk_usage(cfg.root).free < 1024**3:
                raise StorageFull()
            if len(self.open) >= self.max_open:
                old_uid, old = self.open.popitem(last=False)
                old.close()
                self.saved.pop(old_uid, None)
            seed = cfg.root / "seed.apkg"
            initial = None if cfg.demo else seed
            self.open[uid] = Vocabulary(home / "vocabulary", initial, cfg.daily)
        profile = self.open[uid]
        self.open.move_to_end(uid)
        today = date.today()
        if not cfg.demo and self.saved.get(uid) != today:
            # A snapshot before the first session of the day.
            folder = home / "backups"
            folder.mkdir(exist_ok=True)
            target = folder / f"{today}.apkg"
            if not target.exists():
                tmp = target.with_suffix(".tmp")
                tmp.write_bytes(profile.export(include_archive=True))
                tmp.replace(target)
                for expired in sorted(folder.glob("????-??-??.apkg"))[:-7]:
                    expired.unlink()
            sets_file = folder / f"{today}.sqlite"
            if not sets_file.exists():
                tmp = sets_file.with_suffix(".partial")
                backup = sqlite3.connect(tmp)
                try:
                    profile.library.db.backup(backup)
                finally:
                    backup.close()
                tmp.replace(sets_file)
                for expired in sorted(folder.glob("????-??-??.sqlite"))[:-7]:
                    expired.unlink()
            self.saved[uid] = today
        if action in ("view", "dashboard"):
            self.personalizer.check(home / "vocabulary", profile)
        return getattr(profile, action)(*args)

    async def call(self, uid, action, *args):
        return await asyncio.get_running_loop().run_in_executor(
            self.worker, partial(self._run, uid, action, *args)
        )

    async def close(self):
        await asyncio.to_thread(self.personalizer.close)
        for profile in self.open.values():
            await asyncio.get_running_loop().run_in_executor(self.worker, profile.close)
        self.worker.shutdown()


class Version(BaseModel):
    version: str = Field(min_length=32, max_length=32)


class Grade(Version):
    rating: int = Field(strict=True, ge=1, le=4)


class Extra(Version):
    amount: int = Field(strict=True, ge=1, le=20)


class RestoreKnown(Version):
    cid: int = Field(strict=True, gt=0, le=2**53-1)


class Limit(Version):
    number: int = Field(strict=True, ge=0, le=100)


class PaceSettings(Limit):
    mode: Literal["calm", "standard", "intensive", "custom"]
    auto: bool = Field(strict=True)


class StartLevel(Version):
    level: Literal["A1", "A2", "B1", "B2", "C1", "C2"]


class Autoplay(BaseModel):
    enabled: bool = Field(strict=True)


class Note(BaseModel):
    text: str = Field(min_length=1, max_length=1500)


class Add(Version):
    sentence: str = Field(min_length=1, max_length=300)
    word: str = Field(min_length=1, max_length=100)
    answer: str = Field(min_length=1, max_length=2000)


class Practice(BaseModel):
    action: Literal["course_index", "course_guide", "sheet",
                    "lesson", "lesson_answer", "lesson_next", "lesson_restart", "lesson_review",
                    "quiz", "quiz_again", "quiz_answer", "quiz_rate", "quiz_next",
                    "diary", "diary_task", "diary_answer", "diary_rate"]
    key: str = Field(min_length=1, max_length=48)
    token: str = Field(default="", max_length=16)
    picked: int | None = Field(default=None, strict=True, ge=0, le=2)
    text: str = Field(default="", max_length=400)


class DayGoal(BaseModel):
    goal: int = Field(strict=True, ge=1, le=5)


class AppLogin(BaseModel):
    name: str = Field(default="Android", max_length=80)


class AppCheck(BaseModel):
    secret: str = Field(min_length=20, max_length=80)


class Recordings(BaseModel):
    names: list[str] = Field(min_length=1, max_length=400)


class SetEdit(Version):
    action: Literal["create", "rename", "membership", "delete", "study"]
    key: str = Field(default="all", max_length=32)
    name: str = Field(default="", max_length=48)
    cid: int | None = Field(default=None, gt=0, le=9007199254740991)
    enabled: bool | None = None


def create(settings=None):
    @asynccontextmanager
    async def lifespan(app):
        cfg = settings or Settings.load()
        app.state.settings = cfg
        if not cfg.demo and not (cfg.root / "seed.apkg").is_file():
            raise RuntimeError("Place a trusted Basic deck at DATA_DIR/seed.apkg first.")
        cfg.root.mkdir(parents=True, exist_ok=True)
        store = Profiles(cfg, loop=asyncio.get_running_loop())
        app.state.profiles = store
        app.state.pairing = Invitations(cfg.root) if cfg.invitations or cfg.public else None
        app.state.feedback = Feedback(cfg.root) if cfg.public else None
        app.state.devices = Devices(cfg.root)
        app.state.ready = asyncio.Event()

        async def run_bot():
            while True:
                try:
                    await serve_bot(cfg, store, pairing=app.state.pairing, ready=app.state.ready,
                                    feedback=app.state.feedback, devices=app.state.devices)
                except Exception as exc:
                    logging.warning("Telegram unavailable (%s), retrying", type(exc).__name__)
                finally:
                    app.state.ready.clear()
                await asyncio.sleep(20)

        task = asyncio.create_task(run_bot()) if cfg.token and not cfg.demo else None
        app.state.bot = task
        try:
            yield
        finally:
            if task:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            if app.state.pairing is not None:
                app.state.pairing.close()
            if app.state.feedback is not None:
                app.state.feedback.close()
            await store.close()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    def phone(request: Request):
        """The learner and the phone behind a token of the Android app."""
        cfg = request.app.state.settings
        kind, _, token = request.headers.get("authorization", "").partition(" ")
        found = request.app.state.devices.owner(token) if kind == "Bearer" and 20 <= len(token) <= 80 else None
        if not found:
            raise HTTPException(401, "Войди в приложение ещё раз.")
        pairing = request.app.state.pairing
        if not (cfg.demo or found[0] in cfg.users or pairing is not None and pairing.allowed(found[0])):
            raise HTTPException(403, "Открой бота и нажми «Запустить».")
        return found

    def authenticate(request: Request, x_telegram_init_data: str, *, launch=False):
        cfg = request.app.state.settings
        if request.headers.get("authorization"):
            return phone(request)[0]
        if cfg.demo:
            if request.client.host not in {"127.0.0.1", "::1", "testclient"}:
                raise HTTPException(403, "Локальный режим.")
            return 1
        if not x_telegram_init_data or len(x_telegram_init_data)>8192:
            raise HTTPException(401, "Открой приложение из Telegram.")
        return identity(cfg, x_telegram_init_data, request.app.state.pairing, launch=launch)

    async def user(request: Request, x_telegram_init_data: str = Header(default="")):
        return authenticate(request, x_telegram_init_data)

    async def launch_user(request: Request, x_telegram_init_data: str = Header(default="")):
        return authenticate(request, x_telegram_init_data, launch=True)

    app.add_middleware(CompressedAssets, compresslevel=6)
    scripts = page_scripts(ROOT / "dist/index.html")

    @app.middleware("http")
    async def privacy(request, call_next):
        if request.method == "POST" and int(request.headers.get("content-length", "0")) > 32768:
            return JSONResponse({"detail":"Слишком большой запрос."}, status_code=413)
        res = await call_next(request)
        # A recording and a built script never change under their names. Everything else belongs to one learner.
        lasting = request.url.path.startswith(("/audio/", "/assets/")) and res.status_code in (200, 206, 304)
        res.headers["Cache-Control"] = "public, max-age=31536000, immutable" if lasting else "no-store"
        res.headers["Referrer-Policy"] = "no-referrer"
        res.headers["X-Content-Type-Options"] = "nosniff"
        res.headers["Content-Security-Policy"] = (
            f"default-src 'self'; script-src 'self'{scripts}; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; object-src 'none'; base-uri 'none'; form-action 'none'"
        )
        return res

    async def change(uid, name, *args):
        try:
            result = await app.state.profiles.call(uid, name, *args)
            if name in ("grammar", "dialogues", "reading"):
                result["voice"] = voice.heard(result.get("parts", []) if name == "reading" else result)
            return result
        except Conflict:
            raise HTTPException(409, "Карточка уже изменилась. Открой текущую.") from None
        except StalePractice:
            raise HTTPException(409, "Задание уже изменилось. Открой тему заново.") from None
        except StorageFull:
            raise HTTPException(503, "Сейчас не удалось создать профиль. Попробуй чуть позже.") from None
        except ValueError as err:
            if name in ("add", "browse", "edit_set", "detail", "grammar", "reading", "dialogues", "drills", "friends", "set_pace"):
                raise HTTPException(422, str(err)) from None
            raise

    @app.get("/api/health")
    async def health():
        task = app.state.bot
        if task and (task.done() or not app.state.ready.is_set()):
            raise HTTPException(503, "Telegram unavailable")
        return {"ok": True, "bot": bool(task)}

    @app.get("/api/vocabulary")
    async def review(uid: int = Depends(user)):
        return await change(uid, "view")

    async def friends_result(uid, body=None):
        result = await change(uid, "friends", body)
        result["direct"] = bool(app.state.settings.public and app.state.profiles.main_app_enabled)
        return result

    @app.get("/api/friends")
    async def friends(uid: int = Depends(launch_user)):
        return await friends_result(uid)

    @app.post("/api/friends")
    async def friend_action(request: Request, body: dict, x_telegram_init_data: str = Header(default="")):
        uid = authenticate(request, x_telegram_init_data, launch=body.get("action") == "preview")
        return await friends_result(uid, body)

    @app.get("/api/grammar")
    async def lessons(uid: int = Depends(user)):
        return await change(uid, "grammar")

    @app.post("/api/grammar")
    async def practice(body: Practice, uid: int = Depends(user)):
        return await change(uid, "grammar", body.action, body.key, body.token, body.picked, body.text)

    @app.get("/api/today")
    async def dashboard(uid: int = Depends(launch_user)):
        return await change(uid, "dashboard")

    @app.get("/api/progress")
    async def progress(uid: int = Depends(user)):
        return await change(uid, "progress")

    @app.post("/api/today")
    async def goal(body: DayGoal, uid: int = Depends(user)):
        return await change(uid, "dashboard", body.goal)

    @app.get("/api/drills")
    async def drills(uid: int = Depends(user)):
        return await change(uid, "drills")

    @app.post("/api/drills")
    async def drill_action(body: dict, uid: int = Depends(user)):
        return await change(uid, "drills", body)

    @app.get("/api/dialogues")
    async def dialogues(uid: int = Depends(user)):
        return await change(uid, "dialogues")

    @app.post("/api/dialogues")
    async def dialogue_action(body: dict, uid: int = Depends(user)):
        return await change(uid, "dialogues", body)

    @app.get("/api/reading")
    async def reading(uid: int = Depends(user)):
        return await change(uid, "reading")

    @app.post("/api/reading")
    async def reading_action(body: dict, uid: int = Depends(user)):
        return await change(uid, "reading", body)

    @app.get("/api/library")
    async def library(key: str = Query("all", max_length=32), q: str = Query("", max_length=100),
                      offset: int = Query(0, ge=0, le=1000000), uid: int = Depends(user)):
        return await change(uid, "browse", key, q, offset)

    @app.get("/api/library/{cid}")
    async def detail(cid: int, uid: int = Depends(user)):
        return await change(uid, "detail", cid)

    @app.post("/api/library")
    async def edit(body: SetEdit, uid: int = Depends(user)):
        return await change(uid, "edit_set", body.version, body.action, body.key, body.name, body.cid, body.enabled)

    @app.post("/api/feedback")
    async def feedback(body: Note, uid: int = Depends(user)):
        box = app.state.feedback
        if box is None:
            raise HTTPException(404, "Обратная связь не подключена.")
        try:
            return {"id": box.add(uid, body.text)}
        except TooSoon as error:
            raise HTTPException(429, str(error)) from None
        except ValueError as error:
            raise HTTPException(422, str(error)) from None

    @app.post("/api/vocabulary/answer")
    async def answer(body: Grade, uid: int = Depends(user)):
        return await change(uid, "grade", body.version, body.rating)

    @app.post("/api/vocabulary/undo")
    async def undo(body: Version, uid: int = Depends(user)):
        return await change(uid, "undo", body.version)

    @app.post("/api/vocabulary/extra")
    async def extra(body: Extra, uid: int = Depends(user)):
        return await change(uid, "extra", body.version, body.amount)

    @app.post("/api/vocabulary/known")
    async def mark_known(body: Version, uid: int = Depends(user)):
        return await change(uid, "mark_known", body.version)

    @app.post("/api/vocabulary/restore")
    async def restore_known(body: RestoreKnown, uid: int = Depends(user)):
        return await change(uid, "restore_known", body.version, body.cid)

    @app.get("/api/vocabulary/start")
    async def start_levels(uid: int = Depends(user)):
        return await change(uid, "start_levels")

    @app.post("/api/vocabulary/start")
    async def set_start(body: StartLevel, uid: int = Depends(user)):
        return await change(uid, "set_start", body.version, body.level)

    @app.post("/api/vocabulary/limit")
    async def limit(body: Limit, uid: int = Depends(user)):
        return await change(uid, "limit", body.version, body.number)

    @app.post("/api/vocabulary/pace")
    async def pace(body: PaceSettings, uid: int = Depends(user)):
        return await change(uid, "set_pace", body.version, body.mode, body.number, body.auto)

    @app.post("/api/vocabulary/autoplay")
    async def autoplay(body: Autoplay, uid: int = Depends(user)):
        return await change(uid, "set_autoplay", body.enabled)

    @app.post("/api/vocabulary/add")
    async def add(body: Add, uid: int = Depends(user)):
        return await change(uid, "add", body.version, body.sentence.strip(), body.word.strip(), body.answer.strip())

    # The Android app --------------------------------------------------------------

    @app.post("/api/app/login")
    async def app_login(request: Request, body: AppLogin):
        cfg, devices = app.state.settings, app.state.devices
        try:
            result = await asyncio.to_thread(devices.begin, body.name)
        except Busy as error:
            raise HTTPException(503, str(error)) from None
        if cfg.demo and request.client.host in {"127.0.0.1", "::1", "testclient"}:
            await asyncio.to_thread(devices.confirm, result["code"], 1, result["number"])
        elif not app.state.profiles.bot_name:
            raise HTTPException(503, "Бот сейчас недоступен. Попробуй чуть позже.")
        return {**result, "bot": app.state.profiles.bot_name}

    @app.post("/api/app/check")
    async def app_check(body: AppCheck):
        try:
            token, account = await asyncio.to_thread(app.state.devices.check, body.secret)
        except Expired as error:
            raise HTTPException(410, str(error)) from None
        return {"token": token, "account": account}

    @app.post("/api/app/logout")
    async def app_logout(request: Request):
        uid, _ = phone(request)
        await asyncio.to_thread(app.state.devices.forget, uid, request.headers["authorization"].partition(" ")[2])
        return {"ok": True}

    @app.post("/api/app/sync")
    async def app_sync(request: Request):
        uid, device = phone(request)
        raw = await request.body()
        try:
            if request.headers.get("content-encoding") == "gzip":
                raw = app_content.unpack(raw)
            body = json.loads(raw)
        except (ValueError, OSError, EOFError):
            raise HTTPException(422, "Не удалось прочитать данные с телефона.") from None
        try:
            result = await app.state.profiles.call(uid, "app_sync", body, device)
        except StorageFull:
            raise HTTPException(503, "Сейчас не удалось создать профиль. Попробуй чуть позже.") from None
        except Outdated as error:
            raise HTTPException(503, str(error)) from None
        except SyncError as error:
            raise HTTPException(422, str(error)) from None
        result.update(content=await asyncio.to_thread(app_content.mark), release=app_content.release())
        return Response(await asyncio.to_thread(app_content.pack, result), media_type="application/json",
                        headers={"Content-Encoding": "gzip"})

    @app.get("/api/app/content")
    async def app_pack(request: Request):
        phone(request)
        return Response(await asyncio.to_thread(app_content.packed), media_type="application/json",
                        headers={"Content-Encoding": "gzip"})

    @app.post("/api/app/audio")
    async def app_audio(request: Request, body: Recordings):
        phone(request)
        return Response(await asyncio.to_thread(voice.bundle, body.names), media_type="application/octet-stream")

    @app.get("/app/{file}")
    async def app_file(file: str):
        path = app_content.download(file)
        if path is None:
            raise HTTPException(404, "Файла нет.")
        return FileResponse(path, media_type="application/vnd.android.package-archive", filename=file)

    @app.get("/audio/{part}/{file}")
    async def recording(part: str, file: str):
        # Only the listed names exist, so a path can't lead anywhere else.
        name = f"{part}/{file}"
        if name not in voice.index or not (voice.folder / name).is_file():
            raise HTTPException(404, "Записи нет.")
        return FileResponse(voice.folder / name, media_type="audio/mpeg")

    if (ROOT / "dist").is_dir():
        app.mount("/", StaticFiles(directory=ROOT / "dist", html=True), name="frontend")
    return app


app = create()
