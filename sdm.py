"""Verify one specific NTAG 424 DNA AES SDM profile.

NXP AN12196 (rev. 2.0), sections 3.4.2.2 and 3.4.4.2.1.
https://www.nxp.com/docs/en/application-note/AN12196.pdf
Encrypted PICCData, UID + counter, SDMMACInputOffset == SDMMACOffset.
"""
import hmac
import re
from dataclasses import dataclass
from secrets import token_bytes

from cryptography.hazmat.primitives import cmac
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

PAIR = re.compile(rb"e=([0-9A-Fa-f]{32})&c=([0-9A-Fa-f]{16})")


@dataclass(frozen=True)
class Reading:
    uid: bytes
    counter: int


def aes_cmac(key: bytes, message: bytes) -> bytes:
    calc = cmac.CMAC(algorithms.AES128(key))
    calc.update(message)
    return calc.finalize()


class Verifier:
    def __init__(self, meta_key: bytes, file_keys: dict[bytes, bytes], *, example=False):
        if len(meta_key) != 16 or not file_keys:
            raise ValueError("鍵の長さまたは登録件数を確認してください")
        if any(len(u) != 7 or len(k) != 16 for u, k in file_keys.items()):
            raise ValueError("UIDまたは鍵の長さを確認してください")
        keys = [meta_key, *file_keys.values()]
        if not example and (bytes(16) in keys or len(set(keys)) != len(keys)):
            raise ValueError("初期鍵や鍵の使い回しは実機モードで使用できません")
        self._meta = meta_key
        self._files = dict(file_keys)
        self._dummy = token_bytes(16)

    def verify(self, pair: bytes) -> Reading | None:
        match = PAIR.fullmatch(pair)
        if not match:
            return None
        enc, supplied = (bytes.fromhex(x.decode("ascii")) for x in match.groups())
        dec = Cipher(algorithms.AES128(self._meta), modes.CBC(bytes(16))).decryptor()
        data = dec.update(enc) + dec.finalize()
        uid, raw_counter = data[1:8], data[8:11]
        # Do not treat decrypted fields as authenticated before verifying the MAC.
        key = self._files.get(uid, self._dummy)
        sv2 = bytes.fromhex("3CC300010080") + uid + raw_counter
        session_key = aes_cmac(key, sv2)
        # Zero-length input is specific to this profile. Truncate to bytes 1,3,...,15.
        expected = aes_cmac(session_key, b"")[1::2]
        if not hmac.compare_digest(expected, supplied):
            return None
        counter = int.from_bytes(raw_counter, "little")
        if data[0] != 0xC7 or uid not in self._files or counter == 0:
            return None
        return Reading(uid, counter)
