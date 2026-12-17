"""E2: recall and precision of the upload's secret / personal-data scan (`store.check_content`).

Every value is fake and built at run time: no literal here looks like a live key, and the Thai ID numbers come
from the checksum formula with a fixed seed."""

from __future__ import annotations

import random

import pytest

from depgraph_upload.store import check_content, thai_id_checksum_ok


def fake_thai_id(seed: int) -> str:
    rnd = random.Random(seed)
    d = [rnd.randint(1, 8)] + [rnd.randint(0, 9) for _ in range(11)]
    d.append((11 - sum(x * (13 - i) for i, x in enumerate(d)) % 11) % 10)
    return "".join(map(str, d))


def kinds(text: str) -> set[str]:
    return set(check_content(text.encode("utf-8"), 10**7).sensitive)


TID = fake_thai_id(7)
assert thai_id_checksum_ok(TID)
HEX = "0123456789abcdef"


def rand(alphabet: str, n: int, seed: int = 1) -> str:
    r = random.Random(seed)
    return "".join(r.choice(alphabet) for _ in range(n))


ALNUM = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
FOUND = {  # shapes the scan is meant to catch, and does
    "thai id, plain": TID,
    "thai id, dashes": f"{TID[0]}-{TID[1:5]}-{TID[5:10]}-{TID[10:12]}-{TID[12]}",
    "thai id after thai text": "เลขบัตร" + TID,
    "email after thai text": "ติดต่อ" + "someone" + "@" + "example.org",
    "aws key": "AKIA" + rand("ABCDEFGHIJKLMNOPQRSTUVWXYZ234567", 16),
    "github token": "gh" + "p_" + rand(ALNUM, 36),
    "secret assignment": "api_key = " + rand(ALNUM, 24),
    # prefixed names, JSON and code spans (decision 127)
    "prefixed password": "DB_PASS" + "WORD=" + rand(ALNUM, 12),
    "aws secret key": "AWS_SECRET_ACCESS" + "_KEY=" + rand(ALNUM, 40),
    "prefixed api key": "LLM_API" + "_KEY=" + rand(ALNUM, 16),
    "client secret": "client_" + "secret: " + rand(ALNUM, 16),
    "camel case token": "access" + "Token: " + rand(ALNUM, 16),
    "json password": '"pass' + 'word": "' + rand(ALNUM, 12) + '"',
    "password in a code span": "password: `" + rand(ALNUM, 12) + "`",
    # caught only by accident, as an email address (`<password>@db.internal`)
    "credentials in a url": "postgres://" + "admin:" + rand(ALNUM, 12) + "@db.internal:5432/app",
}
MISSED = {  # common shapes the scan does not catch (QA-019)
    "thai id with spaces (as printed on the card)": f"{TID[0]} {TID[1:5]} {TID[5:10]} {TID[10:12]} {TID[12]}",
    "password with symbols": "password: " + "Pa$$w0rd!" + rand("#@!%", 4),
    "thai label for password": "รหัสผ่าน: " + rand(ALNUM, 12),
    "jwt": "eyJ" + rand(ALNUM, 20) + ".eyJ" + rand(ALNUM, 30) + "." + rand(ALNUM, 40),
    "openai-style key": "sk-" + rand(ALNUM, 48),
    "google api key": "AI" + "za" + rand(ALNUM + "_-", 35),
    "thai mobile number": "โทร 08" + rand("0123456789", 1) + "-" + rand("0123456789", 3) + "-" + rand("0123456789", 4),
}


@pytest.mark.parametrize("name", sorted(FOUND))
def test_the_scan_finds(name: str) -> None:
    assert kinds(f"Some text {FOUND[name]} more text.\n")


@pytest.mark.parametrize("name", sorted(MISSED))
def test_the_scan_misses(name: str) -> None:
    assert kinds(f"Some text {MISSED[name]} more text.\n")


@pytest.mark.parametrize("seed", range(3))
def test_digits_inside_a_uuid_or_hash_are_not_a_thai_id(seed: int) -> None:
    """False alarm seen 4 times on the public K8s pages (release-note hashes, Secret uids): the lookarounds only
    exclude digits, so 13 digits inside a hex string count when the checksum happens to pass (1 in 10)."""
    tid = fake_thai_id(100 + seed)
    uid = f"uid: c{rand(HEX, 3, seed)}ad9e-e{rand(HEX, 3, seed)}-11e9-{tid[:4]}-{tid[4:]}"
    hexy = f"commit {rand(HEX, 8, seed)}f{tid}b{rand(HEX, 8, seed)}"
    assert "thai_national_id" not in kinds(uid.replace(f"{tid[:4]}-{tid[4:]}", tid[:4] + tid[4:])) | kinds(hexy)


def test_the_scan_reports_kind_and_count_only() -> None:
    """A flagged file is refused at commit (service.commit, 422); the scan result holds no matched text."""
    assert check_content(("password = " + rand(ALNUM, 16)).encode(), 10**7).sensitive == {"secret_assignment": 1}


NOT_SENSITIVE = {  # false alarms seen on the public K8s pages after the QA-019 patterns were widened
    "shell substitution": "TOKEN=$(kubectl get secret default-token -o jsonpath='{.data.token}')",
    "quoted shell substitution": 'DB_TOKEN="$(kubectl get secret default-token)"',
    "yaml key with keys under it": "serviceAccountToken:\n    audience: vault\n    expirationSeconds: 7200",
    "decimals in a table": f"0.5 1.{TID} 2.25",
}


@pytest.mark.parametrize("name", sorted(NOT_SENSITIVE))
def test_known_false_alarms_stay_quiet(name: str) -> None:
    assert not kinds(f"Some text {NOT_SENSITIVE[name]} more text.\n")
