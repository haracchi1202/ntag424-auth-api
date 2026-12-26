"""NTAG 424 DNA / AES SDM, single-lot internal verification API."""
import argparse
import hashlib
import json
import os
import re
import sqlite3
import stat
import tempfile
from contextlib import closing
from pathlib import Path

import uvicorn
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect, Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from sdm import Verifier

HOST = "127.0.0.1"
PORT = 8042


def unique_object(entries):
    values = dict(entries)
    if len(values) != len(entries):
        raise ValueError("duplicate field")
    return values


def parse_hex(value, size):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Fa-f0-9]{%d}" % (size * 2), value):
        raise ValueError("invalid hex")
    return bytes.fromhex(value)


def load_private_config(path: Path):
    """Read one private deployment secret, never from an HTTP request."""
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or (os.name == "posix" and info.st_mode & 0o077):
        raise ValueError("private file required")
    if path.resolve().is_relative_to(Path(__file__).resolve().parent):
        raise ValueError("keep secrets outside this project")
    cfg = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_object)
    if not isinstance(cfg, dict) or set(cfg) != {"meta_key", "cards"} or not isinstance(cfg["cards"], list):
        raise ValueError("config schema")
    keys, floors = {}, {}
    for row in cfg["cards"]:
        if not isinstance(row, dict) or set(row) != {"uid", "file_key", "last_counter"}:
            raise ValueError("card schema")
        uid = parse_hex(row["uid"], 7)
        n = row["last_counter"]
        if uid in keys or type(n) is not int or not 0 <= n < 0xFFFFFF:
            raise ValueError("uid or counter")
        keys[uid], floors[uid] = parse_hex(row["file_key"], 16), n
    return Verifier(parse_hex(cfg["meta_key"], 16), keys), floors


def card_id(uid):
    return hashlib.sha256(uid).digest()


def init_db(db: Path, floors: dict[bytes, int]):
    # Initialization is explicit and never overwrites an existing counter database.
    db.touch(mode=0o600, exist_ok=False)
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("""CREATE TABLE counters(
            card_id BLOB PRIMARY KEY NOT NULL, last_counter INTEGER NOT NULL
            CHECK(last_counter BETWEEN 0 AND 16777215))""")
        conn.executemany("INSERT INTO counters VALUES(?,?)",
                         [(card_id(uid), n) for uid, n in floors.items()])


def connect(db):
    return sqlite3.connect(db.resolve().as_uri() + "?mode=rw", uri=True, timeout=4)


def check_db(db, floors):
    with closing(connect(db)) as conn:
        known = dict(conn.execute("SELECT card_id,last_counter FROM counters"))
    if len(known) != len(floors) or any(known.get(card_id(k), -1) < n for k, n in floors.items()):
        raise ValueError("mismatched lot or stale data")


def accept(db, reading):
    if reading is None:
        return False
    with closing(connect(db)) as conn, conn:
        cur = conn.execute("""UPDATE counters SET last_counter=?
                WHERE card_id=? AND last_counter < ?""",
                (reading.counter, card_id(reading.uid), reading.counter))
        return cur.rowcount == 1


def answer(code):
    return JSONResponse({"result": "OK" if code == 200 else "NG"},
                        status_code=code, headers={"Cache-Control": "no-store"})


def make_app(verifier: Verifier, db: Path):
    def authorize(pair):
        return accept(db, verifier.verify(pair))

    async def verify(request: Request):
        if (request.scope["query_string"] or "origin" in request.headers
                or request.headers.get("content-type","").split(";")[0].strip().lower() != "application/json"):
            return answer(400)
        raw = bytearray()
        try:
            async for chunk in request.stream():
                if len(raw) + len(chunk) > 256:
                    return answer(400)
                raw.extend(chunk)
            body = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object)
            if not isinstance(body, dict) or set(body) != {"e", "c"}:
                return answer(400)
            parse_hex(body["e"], 16)
            parse_hex(body["c"], 8)
        except (ValueError, ClientDisconnect, RecursionError):
            return answer(400)
        pair = ("e=" + body["e"] + "&c=" + body["c"]).encode("ascii")
        try:
            valid = await run_in_threadpool(authorize, pair)
        except (sqlite3.Error, OSError):
            return answer(503)
        return answer(200 if valid else 403)

    app = Starlette(routes=[Route("/verify", verify, methods=["POST"])])
    app.router.redirect_slashes = False
    return app


def serve(verifier, db):
    uvicorn.run(make_app(verifier, db), host=HOST, port=PORT, access_log=False,
                server_header=False, proxy_headers=False, ws="none")


def main():
    if os.name == "posix":
        os.umask(0o077)
    parser = argparse.ArgumentParser(description="NTAG 424 DNA 検証専用 API")
    modes = parser.add_subparsers(dest="mode", required=True)
    modes.add_parser("demo", help="NXPの公開テスト値専用。一時DBを使用")
    for name in ("init", "run"):
        sub = modes.add_parser(name)
        sub.add_argument("--secret", type=Path, required=True)
        sub.add_argument("--db", type=Path, required=True)
    args = parser.parse_args()
    if args.mode == "demo":
        # NXP AN12196 Table 4. Never use these public keys in the real configuration.
        uid = bytes.fromhex("04DE5F1EACC040")
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder)/"demo.sqlite3"
            init_db(db, {uid: 0})
            serve(Verifier(bytes(16), {uid: bytes(16)}, example=True), db)
        return
    try:
        verifier, floors = load_private_config(args.secret)
        if args.mode == "init":
            init_db(args.db, floors)
            print("試作用のカウンターDBを作成しました。")
        else:
            check_db(args.db, floors)
            serve(verifier, args.db)
    except (OSError, ValueError, sqlite3.Error, RecursionError):
        raise SystemExit("起動できません。秘密ファイルの形式・保存場所・権限、鍵の重複、DBとロットの対応を確認してください。") from None


if __name__ == "__main__":
    main()
