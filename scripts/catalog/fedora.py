# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 FantasmaGlad
import re
import subprocess
import tempfile
from pathlib import Path

from catalog import keyring
from catalog.network import SourceError, fetch_bytes, fetch_text


FEDORA_SECURITY = "https://fedoraproject.org/security/"


FEDORA_KEYS = "https://fedoraproject.org/fedora.gpg"


def fedora_signer(release, fetch_text=fetch_text, fetch_raw=fetch_bytes, pinned=keyring.PINNED_KEYS):
    """Fedora signs each release with its own key. A pinned key named `Fedora (N)` is used first; otherwise the
    fingerprint printed under `Fedora N` on fedoraproject.org/security selects, in fedoraproject.org/fedora.gpg,
    the key that carries both that fingerprint and that user id."""
    owner = f"Fedora ({release}) <fedora-{release}-primary@fedoraproject.org>"
    for fingerprint, uids in keyring.key_owners(pinned).items():
        if owner in uids:
            return fingerprint
    page = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", fetch_text(FEDORA_SECURITY)))
    found = re.search(rf"\bFedora {re.escape(release)} ID: \S+ \S+ Fingerprint: ((?:[0-9A-F]{{4}} ?){{10}})", page)
    if not found:
        raise SourceError(f"{FEDORA_SECURITY}: no fingerprint for Fedora {release}")
    fingerprint = found[1].replace(" ", "")
    with tempfile.TemporaryDirectory() as work:
        home = Path(work)
        home.chmod(0o700)
        (home / "keys").write_bytes(fetch_raw(FEDORA_KEYS))
        gpg = ["gpg", "--batch", "--homedir", str(home)]
        subprocess.run(gpg + ["--import", str(home / "keys")], capture_output=True)
        exported = subprocess.run(gpg + ["--armor", "--export", fingerprint], capture_output=True).stdout
    candidate = keyring.FETCHED_KEYS / f"{fingerprint}.asc"
    candidate.write_bytes(exported)
    if owner not in keyring.key_owners(keyring.FETCHED_KEYS).get(fingerprint, []):
        candidate.unlink()
        raise SourceError(f"{FEDORA_KEYS}: no key {fingerprint} for {owner}")
    return fingerprint
