import asyncio
import json
from pathlib import Path
import secrets
import sqlite3
import tempfile
import unittest

import httpx
from demo_request import sample
from sdm import Reading, Verifier
from server import init_db, check_db, accept, load_private_config, make_app

UID = bytes.fromhex("04DE5F1EACC040")


class ApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Path(temp.name)/"test.sqlite3"
        init_db(self.db, {UID:0})
        self.v = Verifier(bytes(16),{UID:bytes(16)},example=True)
        self.client = self.open_client(self.v)

    def open_client(self,v):
        client = httpx.AsyncClient(transport=httpx.ASGITransport(app=make_app(v,self.db)),
                                   base_url="http://127.0.0.1:8042")
        self.addAsyncCleanup(client.aclose)
        return client

    async def post(self, data=sample):
        return await self.client.post("/verify",json=data)

    async def test_official_and_replay(self):
        self.assertEqual(self.v.verify(("e="+sample["e"]+"&c="+sample["c"]).encode()), Reading(UID,61))
        r = await self.post()
        self.assertEqual((r.status_code,r.json()),(200,{"result":"OK"}))
        self.assertEqual(r.headers["cache-control"],"no-store")
        fresh = self.open_client(self.v)
        r = await fresh.post("/verify",json=sample)
        self.assertEqual((r.status_code,r.json()),(403,{"result":"NG"}))

    async def test_parallel(self):
        replies = await asyncio.gather(*(self.post() for _ in range(8)))
        self.assertEqual(sorted(r.status_code for r in replies), [200]+[403]*7)

    async def test_bad_c_and_e_no_consumption(self):
        for data in [dict(sample,c="0"*16),dict(sample,e="0"*32)]:
            self.assertEqual((await self.post(data)).status_code,403)
        self.assertEqual((await self.post()).status_code,200)

    async def test_unknown_uid_and_wrong_keys(self):
        for m,u,k in [(bytes(16),b"x"*7,bytes(16)), (b"x"*16, UID,bytes(16)), (bytes(16),UID,b"z"*16)]:
            client = self.open_client(Verifier(m,{u:k},example=True))
            self.assertEqual((await client.post("/verify",json=sample)).status_code,403)

    async def test_reject_malformed(self):
        for data in [{},[],dict(sample,c=0),dict(sample,e="x"*32),dict(sample,e=" "),dict(sample,key="unexpected")]:
            self.assertEqual((await self.post(data)).status_code,400)
        for data in [b'{"e":"x","e":"y","c":"z"}',b' '*300,b'not-json']:
            r=await self.client.post("/verify",content=data,headers={"Content-Type":"application/json"})
            self.assertEqual(r.status_code,400)
        self.assertEqual((await self.client.get("/verify")).status_code,405)
        self.assertEqual((await self.client.get("/tap")).status_code,404)
        self.assertEqual((await self.post()).status_code,200)

    async def test_order_and_restart(self):
        self.assertTrue(accept(self.db,Reading(UID,45)))
        self.assertFalse(accept(self.db,Reading(UID,44)))
        self.assertFalse(accept(self.db,Reading(UID,45)))
        self.assertFalse(accept(self.db,Reading(bytes(7),60)))
        self.assertTrue(accept(self.db,Reading(UID,47)))
        with self.assertRaises(FileExistsError):
            init_db(self.db,{UID:0})
        check_db(self.db,{UID:47})
        with self.assertRaises(ValueError):
            check_db(self.db,{UID:48})

    async def test_unavailable(self):
        self.db.unlink()
        reply=await self.post()
        self.assertEqual((reply.status_code,reply.json()),(503,{"result":"NG"}))
        self.assertFalse(self.db.exists())

    async def test_private_config(self):
        secret = self.db.parent / "private.json"
        secret.touch(mode=0o600)
        cfg={"meta_key":secrets.token_hex(16),"cards":[{"uid":UID.hex(),"file_key":secrets.token_hex(16),"last_counter":11}]}
        secret.write_text(json.dumps(cfg))
        verifier,floors=load_private_config(secret)
        self.assertEqual(floors,{UID:11})
        self.assertIsNone(verifier.verify(("e="+sample["e"]+"&c="+sample["c"]).encode()))
        for bad in [dict(cfg,meta_key="0"*32),dict(cfg,meta_key=cfg["cards"][0]["file_key"]),dict(cfg,cards=cfg["cards"]*2)]:
            secret.write_text(json.dumps(bad))
            with self.assertRaises(ValueError):
                load_private_config(secret)
