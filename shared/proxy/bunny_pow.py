from __future__ import annotations

import re
from urllib.parse import urljoin

from argon2.low_level import Type, hash_secret_raw

POW_RE = re.compile(rb'data-pow="([^"]+)"')
VERIFY_PATH = "/.bunny-shield/verify-pow"
DEFAULT_DIFFICULTY = 13


def extract_pow(body: bytes | None) -> str | None:
    match = POW_RE.search(body or b"")
    return match.group(1).decode("ascii", "replace") if match else None


def meets_difficulty(digest: bytes, difficulty: int = DEFAULT_DIFFICULTY) -> bool:
    hexed = digest.hex()
    zeros = "0" * (difficulty // 8)
    if not hexed.startswith(zeros):
        return False
    return (int(hexed[len(zeros)], 16) & (0xFF >> ((len(zeros) + 1) * 8 - difficulty))) == 0


def pow_hash(userkey: str, challenge: str, nonce: int) -> bytes:
    return hash_secret_raw(
        (challenge + str(nonce)).encode(),
        userkey.encode(),
        time_cost=2,
        memory_cost=512,
        parallelism=1,
        hash_len=32,
        type=Type.ID,
    )


def solve(pow_value: str, difficulty: int = DEFAULT_DIFFICULTY, max_nonce: int = 1_000_000) -> int | None:
    userkey, challenge = pow_value.split("#")[:2]
    for nonce in range(max_nonce):
        if meets_difficulty(pow_hash(userkey, challenge, nonce), difficulty):
            return nonce
    return None


def verify_url(page_url: str) -> str:
    return urljoin(page_url, VERIFY_PATH)


def response_header(pow_value: str, nonce: int) -> str:
    return f"{pow_value}#{nonce}"
