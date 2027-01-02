# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 FantasmaGlad
import contextlib
import subprocess
import tempfile
from pathlib import Path

from catalog import keyring
from catalog.fedora import fedora_signer
from catalog.network import SourceError


SPENT = ("REVKEYSIG", "EXPKEYSIG", "EXPSIG")


def keyring_of(signer, keys, folder):
    key = keys / f"{signer}.asc"
    if not key.is_file() and (keyring.FETCHED_KEYS / key.name).is_file():
        key = keyring.FETCHED_KEYS / key.name
    dearmored = subprocess.run(
        ["gpg", "--batch", "--dearmor", "--output", str(folder / "keyring"), str(key)], capture_output=True
    )
    if dearmored.returncode != 0:
        raise SourceError(f"{key.name}: pinned key unreadable")
    return ["gpgv", "--status-fd", "1", "--keyring", str(folder / "keyring")]


def refusal(status, returncode, signer):
    lines = [line.split() for line in status.decode("ascii", "replace").splitlines() if line.startswith("[GNUPG:] ")]
    spent = next((line[1] for line in lines if line[1] in SPENT), None)
    if spent:
        return f"not signed by {signer}: {spent}"
    valid = any(line[1] == "VALIDSIG" and signer in (line[2], line[-1]) for line in lines)
    return None if valid and returncode == 0 else f"not signed by {signer}"


def verify_signed(data, signature, signer, keys=keyring.PINNED_KEYS):
    """The bytes the publisher's key certifies: `data` itself for a detached `signature`, the signed part of
    `data` when it is signed in clear (`signature` is None); text outside that part is never returned."""
    with tempfile.TemporaryDirectory() as work:
        folder = Path(work)
        command = keyring_of(signer, keys, folder)
        (folder / "sums").write_bytes(data)
        if signature is None:
            command += ["--output", str(folder / "signed"), str(folder / "sums")]
        else:
            (folder / "sums.sig").write_bytes(signature)
            command += [str(folder / "sums.sig"), str(folder / "sums")]
        status = subprocess.run(command, capture_output=True)
        refused = refusal(status.stdout, status.returncode, signer)
        if refused:
            raise SourceError(f"hash file {refused}")
        return (folder / "signed").read_bytes() if signature is None else data


class SignedDownload:
    def __init__(self, signature, signer, keys=keyring.PINNED_KEYS):
        self.signature, self.signer, self.keys = signature, signer, keys

    def __enter__(self):
        self.work = tempfile.TemporaryDirectory()
        folder = Path(self.work.name)
        command = keyring_of(self.signer, self.keys, folder)
        (folder / "signature").write_bytes(self.signature)
        self.status = open(folder / "status", "w+b")
        self.gpgv = subprocess.Popen(
            [*command, str(folder / "signature"), "-"],
            stdin=subprocess.PIPE, stdout=self.status, stderr=subprocess.DEVNULL,
        )
        return self

    def update(self, chunk):
        with contextlib.suppress(BrokenPipeError):
            self.gpgv.stdin.write(chunk)

    def require_valid(self, url):
        with contextlib.suppress(BrokenPipeError):
            self.gpgv.stdin.close()
        returncode = self.gpgv.wait()
        self.status.seek(0)
        refused = refusal(self.status.read(), returncode, self.signer)
        if refused:
            raise SourceError(f"{url}: {refused}")

    def __exit__(self, *_):
        self.gpgv.kill()
        with contextlib.suppress(BrokenPipeError):
            self.gpgv.stdin.close()
        self.gpgv.wait()
        self.status.close()
        self.work.cleanup()


def signer_of(signature):
    if "signer" in signature:
        return signature["signer"]
    if signature.get("signer_from") == "fedora":
        return fedora_signer(signature["release"])
    raise SourceError("signature without a signer")


def signed_text(source, address, fetch_raw, verify):
    """The hash file at `address`, read only once its signature holds. `clearsigned`: the file carries its
    own signature, or a signed copy is published at that address (FreeBSD, on its own website)."""
    signature = source["signature"]
    if signature.get("clearsigned") is True:
        return verify(fetch_raw(address), None, signer_of(signature)).decode()
    if "clearsigned" in signature:
        return verify(fetch_raw(signature["clearsigned"]), None, signer_of(signature)).decode()
    data = fetch_raw(address)
    return verify(data, fetch_raw(address + signature["suffix"]), signer_of(signature)).decode()
