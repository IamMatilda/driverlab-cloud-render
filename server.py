"""Render Free entrypoint. A restart resets the queue, reports and temporary files."""
import hashlib
import os
import re
import secrets
from pathlib import Path

from cloud.jobs import Jobs, check
from local import make_app


class RenderJobs(Jobs):
    def auth(self, header, worker=False):
        token = header.removeprefix("Bearer ")
        digest = hashlib.sha256(token.encode()).hexdigest()
        expected = self.worker if worker else self.viewer
        check(header.startswith("Bearer ") and secrets.compare_digest(digest, expected),
              "Неверный ключ доступа.", 401)


def create():
    folder = Path(os.environ.get("DLC_DATA", "/tmp/driverlab"))
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    hashes = os.environ["DLC_ACCESS"].split(":")
    if len(hashes) != 2 or not all(re.fullmatch("[a-f0-9]{64}", part) for part in hashes):
        raise ValueError("Invalid DLC_ACCESS")
    return make_app(folder, credentials=hashes, hostname=os.environ["RENDER_EXTERNAL_HOSTNAME"],
                    jobs_type=RenderJobs)
