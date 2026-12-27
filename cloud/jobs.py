"""Single private demo workspace. State transitions run under a serializable transaction."""
import json
import re
import secrets
import time
from pathlib import Path

MAX_BYTES = 200 * 1024**2
LEASE = 150
TERMINAL = ("done", "error")
EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm", ".avi"}


class Problem(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def check(ok, message="Недопустимый запрос.", code=400):
    if not ok:
        raise Problem(code, message)


def public(j):
    return {k: v for k, v in j.items() if k != "lease"}


class Jobs:
    def __init__(self, db, files, viewer, worker):
        self.db, self.files = db, files
        self.viewer, self.worker = viewer, worker
        if not (viewer and worker and viewer != worker and min(len(viewer),len(worker)) >= 24):
            raise ValueError("Invalid service credentials")

    def auth(self, header, worker=False):
        expected = "Bearer " + (self.worker if worker else self.viewer)
        check(secrets.compare_digest(header.encode(), expected.encode()), "Неверный ключ доступа.", 401)

    def call(self, method, path, header, body):
        self.auth(header, path.startswith("/api/worker/"))
        check(isinstance(body, dict))
        now = int(time.time())
        if path == "/api/jobs" and method == "POST":
            name, size = body.get("name"), body.get("size")
            check(isinstance(name, str) and 0 < len(name) <= 150 and
                  Path(name).suffix.lower() in EXTENSIONS, "Недопустимое имя или формат видео.")
            check(type(size) is int and 0 < size <= MAX_BYTES, "Ограничение файла — 200 МБ.", 413)
            job = dict(id=secrets.token_hex(16), name=name, size=size, created=now,
                       status="upload", progress=0)
            upload = self.files.upload(job)
            def create(s):
                check(len(s["jobs"]) < 50, "В истории 50 заданий. Удалите старые записи.", 409)
                s["jobs"].insert(0, job)
            self.db.edit(create)
            return dict(job=job, upload=upload)
        if path == "/api/jobs" and method == "GET":
            s = self.db.read()
            return dict(jobs=[public(j) for j in s["jobs"]], online=now-s.get("seen",0) < 35)
        if path == "/api/worker/claim" and method == "POST":
            def claim(s):
                s["seen"] = now
                for j in reversed(s["jobs"]):
                    if j["status"] == "queued" or (j["status"] == "running" and now-j["updated"] > LEASE):
                        j.update(status="running", updated=now, progress=0, seconds=0,
                                 lease=secrets.token_hex(16))
                        return j.copy()
            job = self.db.edit(claim)
            if job:
                job["download"] = self.files.download(job)
            return {"job": job}
        match = re.fullmatch(r"/api/(jobs|reports|worker)/([a-f0-9]{32})(/ready)?", path)
        check(match, "Маршрут не найден.", 404)
        category, uid, ready = match.groups()

        def find(s):
            j = next((j for j in s["jobs"] if j["id"] == uid), None)
            check(j, "Задание не найдено.", 404)
            return j

        if category == "reports" and method == "GET" and not ready:
            job = find(self.db.read())
            check(job["status"] == "done", "Отчёт ещё не готов.", 409)
            return self.db.report(uid)
        if category == "jobs" and method == "DELETE" and not ready:
            def delete(s):
                j = find(s)
                check(j["status"] != "running" or now-j["updated"] > LEASE,
                      "Дождитесь окончания обработки.", 409)
                s["jobs"].remove(j)
            self.db.edit(delete, remove=uid)
            self.files.remove(uid)
            return {"deleted": True}
        if category == "jobs" and method == "POST" and ready:
            item = find(self.db.read())
            check(item["status"] == "upload", "Задание уже отправлено.", 409)
            check(self.files.size(uid) == item["size"], "Файл загружен не полностью.", 409)
            def enqueue(s):
                j = find(s)
                check(j["status"] == "upload", "Задание уже отправлено.", 409)
                j.update(status="queued")
                return public(j)
            return self.db.edit(enqueue)
        if category == "worker" and method == "POST" and not ready:
            status = body.get("status")
            check(status in ("running", "done", "error"))
            report = body.get("report") if status == "done" else None
            if status == "done":
                check(isinstance(report,dict) and {"alerts","timeline","measured"} <= report.keys())
                check(len(json.dumps(report, allow_nan=False)) < 500000)
            def update(s):
                j = find(s)
                check(j["status"] == "running" and body.get("lease") == j.get("lease"),
                      "Задание передано другому исполнителю.", 409)
                j.update(updated=now, status=status)
                s["seen"] = now
                if status == "running":
                    progress, seconds = body.get("progress"), body.get("seconds")
                    check(type(progress) is int and 0 <= progress <= 99)
                    check(isinstance(seconds,(int,float)) and 0 <= seconds <= 301)
                    j.update(progress=progress, seconds=seconds)
                else:
                    del j["lease"]
                    if status == "done":
                        j.update(progress=100, count=len(report["alerts"]))
                    else:
                        j.update(error=str(body.get("error","Ошибка анализа."))[:400])
                return public(j)
            result = self.db.edit(update, save=(uid,report) if report else None)
            if status in TERMINAL:
                self.files.remove(uid)
            return result
        raise Problem(404, "Маршрут не найден.")
