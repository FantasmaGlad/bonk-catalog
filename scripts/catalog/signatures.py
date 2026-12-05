import subprocess
import tempfile
from pathlib import Path

from catalog import keyring
from catalog.fedora import fedora_signer
from catalog.network import SourceError


def verify_signed(data, signature, signer, keys=keyring.PINNED_KEYS):
    """The bytes the publisher's key certifies: `data` itself for a detached `signature`, the signed part of
    `data` when it is signed in clear (`signature` is None); text outside that part is never returned. The key
    is pinned in `keys/<fingerprint>.asc`; a signing subkey of that key is accepted."""
    key = keys / f"{signer}.asc"
    if not key.is_file() and (keyring.FETCHED_KEYS / key.name).is_file():
        key = keyring.FETCHED_KEYS / key.name
    with tempfile.TemporaryDirectory() as work:
        folder = Path(work)
        (folder / "sums").write_bytes(data)
        dearmored = subprocess.run(
            ["gpg", "--batch", "--dearmor", "--output", str(folder / "keyring"), str(key)], capture_output=True
        )
        if dearmored.returncode != 0:
            raise SourceError(f"{key.name}: pinned key unreadable")
        command = ["gpgv", "--status-fd", "1", "--keyring", str(folder / "keyring")]
        if signature is None:
            command += ["--output", str(folder / "signed"), str(folder / "sums")]
        else:
            (folder / "sums.sig").write_bytes(signature)
            command += [str(folder / "sums.sig"), str(folder / "sums")]
        status = subprocess.run(command, capture_output=True)
        # User ids in the status lines need not be UTF-8; VALIDSIG <signing key> ... <primary key> is ASCII, and
        # either key may be the pinned one.
        valid = any(
            line.split()[2] == signer or line.split()[-1] == signer
            for line in status.stdout.decode("ascii", "replace").splitlines()
            if line.startswith("[GNUPG:] VALIDSIG ")
        )
        if status.returncode != 0 or not valid:
            raise SourceError(f"hash file not signed by {signer}")
        return (folder / "signed").read_bytes() if signature is None else data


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
