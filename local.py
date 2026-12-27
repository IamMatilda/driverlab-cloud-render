"""Single-process web panel and queue backed by SQLite and temporary uploads."""
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile
import time
from contextlib import closing

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware
from cloud.jobs import Jobs, Problem, check


class SQLite:
    def __init__(self, path):
        self.path = path
        with closing(sqlite3.connect(path)) as db:
            db.execute("CREATE TABLE IF NOT EXISTS docs (id TEXT PRIMARY KEY, payload TEXT)")
            db.commit()

    @staticmethod
    def load(db, uid):
        row = db.execute("SELECT payload FROM docs WHERE id=?", (uid,)).fetchone()
        if row:
            return json.loads(row[0])
        if uid == "queue":
            return {"jobs":[]}
        raise Problem(404, "Отчёт не найден.")

    def report(self, uid):
        with closing(sqlite3.connect(self.path)) as db:
            return self.load(db, uid)

    def read(self):
        return self.report("queue")

    def edit(self, fn, save=None, remove=None):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            state = self.load(db, "queue")
            result = fn(state)
            for uid, value in [("queue",state)] + ([save] if save else []):
                db.execute("REPLACE INTO docs VALUES (?,?)",(uid,json.dumps(value)))
            if remove:
                db.execute("DELETE FROM docs WHERE id=?", (remove,))
            return result


class Files:
    def __init__(self, folder):
        self.folder = folder
        folder.mkdir(exist_ok=True)

    def path(self, uid):
        check(re.fullmatch("[0-9a-f]{32}", uid), "Видео не найдено.", 404)
        return self.folder / uid

    def upload(self, j):
        return "/media/" + j["id"]

    download = upload

    def size(self, uid):
        path = self.path(uid)
        return path.stat().st_size if path.exists() else -1

    def remove(self, uid):
        self.path(uid).unlink(missing_ok=True)


def make_app(folder=None, *, credentials=None, hostname=None, jobs_type=Jobs):
    if credentials is None:
        from config import DATA, VIEWER, WORKER
        folder = folder or DATA
        credentials = VIEWER, WORKER
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    hosts = [hostname] if hostname else ["127.0.0.1","localhost","testserver"]
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=hosts)
    files = Files(folder / "incoming")
    api = jobs_type(SQLite(folder / "history.sqlite"), files, *credentials)
    for job in api.db.read()["jobs"]:
        if job["status"] in ("done","error") or (job["status"]=="upload" and time.time()-job["created"]>3600):
            files.remove(job["id"])

    @app.exception_handler(Problem)
    async def problem(request, exc):
        return JSONResponse({"error":str(exc)}, exc.status)

    @app.get("/health")
    def health():
        return {"ok":True}

    @app.api_route("/api/{route:path}",methods=["GET","POST","DELETE"])
    async def handle(route: str, request: Request):
        api.auth(request.headers.get("authorization",""),route.startswith("worker/"))
        raw = bytearray()
        async for part in request.stream():
            check(len(raw)+len(part)<600000, "Слишком большой запрос.", 413)
            raw.extend(part)
        try:
            body = json.loads(raw) if raw else {}
        except ValueError:
            raise Problem(400, "Проверьте JSON.")
        result = await run_in_threadpool(api.call,request.method, "/api/"+route,
                                         request.headers.get("authorization",""), body)
        return JSONResponse(result, headers={"Cache-Control":"no-store"})

    @app.put("/media/{uid}")
    async def upload(uid: str, request: Request):
        api.auth(request.headers.get("authorization",""))
        job = next((j for j in api.db.read()["jobs"] if j["id"]==uid), None)
        check(job and job["status"]=="upload", "Загрузка закрыта.",409)
        dest = files.path(uid)
        check(not dest.exists(), "Файл уже загружен.",409)
        with tempfile.NamedTemporaryFile(dir=files.folder, delete=False) as f:
            try:
                async for part in request.stream():
                    check(f.tell()+len(part)<=job["size"], "Превышен размер файла.",413)
                    f.write(part)
                check(f.tell()==job["size"], "Передача прервана.")
                f.close()
                check(any(j["id"]==uid and j["status"]=="upload" for j in api.db.read()["jobs"]),
                      "Загрузка отменена.",409)
                try:
                    os.link(f.name, dest)
                except FileExistsError:
                    raise Problem(409, "Файл уже загружен.")
            finally:
                f.close()
                Path(f.name).unlink(missing_ok=True)
        return {"ok": True}

    @app.get("/media/{uid}")
    def download(uid: str, request: Request):
        api.auth(request.headers.get("authorization",""), worker=True)
        check(files.size(uid)>0, "Видео не найдено.",404)
        return FileResponse(files.path(uid),media_type="application/octet-stream",
                            headers={"Cache-Control":"private, no-store"})

    app.mount("/", StaticFiles(directory=Path(__file__).resolve().parent/"web",html=True))
    return app
