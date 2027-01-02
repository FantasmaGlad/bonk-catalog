#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 FantasmaGlad
import hashlib
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from catalog import fedora, hashes, keyring, network, signatures
from fixtures import HASH_A, HASH_B


class GpgvStatus(unittest.TestCase):
    def test_a_user_id_that_is_not_utf8_does_not_hide_a_valid_signature(self):
        signer = "F" * 40
        status = b"[GNUPG:] GOODSIG 00 Patrick \xc0 Schleizer\n[GNUPG:] VALIDSIG " + b"A" * 40 + b" 2026 0 0 4 0 1 10 00 " + signer.encode() + b"\n"
        answers = iter([
            subprocess.CompletedProcess([], 0, b"", b""),
            subprocess.CompletedProcess([], 0, status, b""),
        ])
        with tempfile.TemporaryDirectory() as keys, mock.patch.object(signatures.subprocess, "run", lambda *a, **k: next(answers)):
            Path(keys, f"{signer}.asc").write_text("key")
            self.assertEqual(signatures.verify_signed(b"sums", b"sig", signer, keys=Path(keys)), b"sums")

    def test_a_spent_signature_or_a_failure_of_gpgv_is_refused(self):
        signer = "F" * 40
        valid = f"[GNUPG:] VALIDSIG {signer} 2026 0 0 4 0 1 10 00 {signer}\n"
        self.assertIsNone(signatures.refusal(valid.encode(), 0, signer))
        self.assertEqual(signatures.refusal(valid.encode(), 1, signer), f"not signed by {signer}")
        for spent in ("EXPSIG", "EXPKEYSIG", "REVKEYSIG"):
            status = f"[GNUPG:] {spent} {signer[:16]} Editeur\n{valid}".encode()
            self.assertEqual(signatures.refusal(status, 0, signer), f"not signed by {signer}: {spent}")


@unittest.skipUnless(subprocess.run(["which", "gpgv"], capture_output=True).returncode == 0, "gpgv absent")
class GpgHome(unittest.TestCase):
    """A throwaway key whose signing subkey signs, as the publishers do."""

    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.TemporaryDirectory()
        cls.home = Path(cls.work.name, "gnupg")
        cls.home.mkdir(mode=0o700)
        cls.keys = Path(cls.work.name, "keys")
        cls.keys.mkdir()
        cls.gpg("--quick-gen-key", "Editeur <e@example.org>", "ed25519", "cert", "never")
        listing = cls.gpg("--with-colons", "--list-keys").stdout
        cls.primary = next(line.split(":")[9] for line in listing.splitlines() if line.startswith("fpr"))
        cls.gpg("--quick-add-key", cls.primary, "ed25519", "sign", "never")
        (cls.keys / f"{cls.primary}.asc").write_bytes(cls.gpg("--armor", "--export", cls.primary, text=False).stdout)

    @classmethod
    def tearDownClass(cls):
        cls.work.cleanup()

    @classmethod
    def gpg(cls, *args, data=None, text=True):
        command = ["gpg", "--batch", "--homedir", str(cls.home), "--passphrase", "", "--pinentry-mode", "loopback"]
        result = subprocess.run(command + list(args), input=data, capture_output=True, text=text, check=True)
        return result


class RealSignatures(GpgHome):
    def clearsign(self, text):
        return self.gpg("--clearsign", data=text).stdout.encode()

    def test_only_the_signed_part_of_a_clearsigned_file_is_kept(self):
        signed = self.clearsign(f"{HASH_A}  a.iso\n")
        smuggled = f"{HASH_B}  b.iso\n".encode() + signed + f"{HASH_B}  c.iso\n".encode()
        kept = signatures.verify_signed(smuggled, None, self.primary, keys=self.keys)
        self.assertEqual(kept.decode().strip(), f"{HASH_A}  a.iso")

    def test_a_changed_clearsigned_file_is_refused(self):
        signed = self.clearsign(f"{HASH_A}  a.iso\n").replace(HASH_A.encode(), HASH_B.encode())
        with self.assertRaises(network.SourceError):
            signatures.verify_signed(signed, None, self.primary, keys=self.keys)

    def test_a_detached_signature_by_the_subkey_holds_for_its_primary_key(self):
        data = f"{HASH_A}  a.iso\n".encode()
        signature = self.gpg("--detach-sign", data=data, text=False).stdout
        self.assertEqual(signatures.verify_signed(data, signature, self.primary, keys=self.keys), data)
        with self.assertRaises(network.SourceError):
            signatures.verify_signed(data + b"x", signature, self.primary, keys=self.keys)

    def test_another_key_is_refused(self):
        other = "0" * 40
        (self.keys / f"{other}.asc").write_bytes((self.keys / f"{self.primary}.asc").read_bytes())
        with self.assertRaises(network.SourceError):
            signatures.verify_signed(self.clearsign("x\n"), None, other, keys=self.keys)


class SpentKeys(GpgHome):
    DATA = f"{HASH_A}  a.iso\n".encode()

    def signed_by(self, name, expiry, *signing):
        self.gpg("--quick-gen-key", name, "ed25519", "sign", expiry, *signing)
        listing = self.gpg("--with-colons", "--list-keys", name).stdout
        signer = next(line.split(":")[9] for line in listing.splitlines() if line.startswith("fpr"))
        return signer, self.gpg("--local-user", signer, "--detach-sign", data=self.DATA, text=False).stdout

    def pin(self, signer):
        (self.keys / f"{signer}.asc").write_bytes(self.gpg("--armor", "--export", signer, text=False).stdout)

    def test_a_signature_by_a_revoked_key_is_refused(self):
        signer, signature = self.signed_by("Revoked <r@example.org>", "never")
        self.pin(signer)
        self.assertEqual(signatures.verify_signed(self.DATA, signature, signer, keys=self.keys), self.DATA)
        certificate = (self.home / "openpgp-revocs.d" / f"{signer}.rev").read_text().replace(":-----BEGIN", "-----BEGIN")
        self.gpg("--import", data=certificate)
        self.pin(signer)
        with self.assertRaisesRegex(network.SourceError, f"not signed by {signer}: REVKEYSIG"):
            signatures.verify_signed(self.DATA, signature, signer, keys=self.keys)

    def test_a_signature_by_an_expired_key_is_refused(self):
        signer, signature = self.signed_by("Expired <x@example.org>", "seconds=1")
        self.pin(signer)
        time.sleep(2)
        with self.assertRaisesRegex(network.SourceError, f"not signed by {signer}: EXPKEYSIG"):
            signatures.verify_signed(self.DATA, signature, signer, keys=self.keys)

    def test_an_expired_signature_is_refused(self):
        self.pin(self.primary)
        signature = self.gpg("--default-sig-expire", "seconds=1", "--detach-sign", data=self.DATA, text=False).stdout
        time.sleep(2)
        with self.assertRaisesRegex(network.SourceError, f"not signed by {self.primary}: EXPSIG"):
            signatures.verify_signed(self.DATA, signature, self.primary, keys=self.keys)


class ExpiringKeys(GpgHome):
    def due(self, name, key_expiry, subkey_expiry=None, now=0):
        self.gpg("--quick-gen-key", name, "ed25519", "cert" if subkey_expiry else "sign", key_expiry)
        listing = self.gpg("--with-colons", "--list-keys", name).stdout
        key = next(line.split(":")[9] for line in listing.splitlines() if line.startswith("fpr"))
        if subkey_expiry:
            self.gpg("--quick-add-key", key, "ed25519", "sign", subkey_expiry)
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, f"{key}.asc").write_bytes(self.gpg("--armor", "--export", key, text=False).stdout)
            return key, keyring.expiring_keys(Path(folder), time.time() + now)

    def test_a_key_that_expires_within_sixty_days_is_reported_before_and_after(self):
        for now in (0, 90 * 86400):
            key, due = self.due(f"Soon{now} <s@example.org>", "59d", now=now)
            day = time.strftime("%Y-%m-%d", time.gmtime(time.time() + 59 * 86400))
            self.assertEqual(due, [{"id": key, "error": f"pinned key of Soon{now} <s@example.org> expires on {day}"}])

    def test_a_signing_subkey_about_to_expire_is_reported(self):
        key, due = self.due("Subkey <k@example.org>", "never", "30d")
        self.assertEqual([one["id"] for one in due], [key])

    def test_a_lasting_key_and_a_subkey_replaced_long_ago_are_not(self):
        self.assertEqual(self.due("Later <l@example.org>", "62d")[1], [])
        self.assertEqual(self.due("Never <n@example.org>", "never", "30d", now=90 * 86400)[1], [])

    def test_the_pinned_keys_are_all_read(self):
        found = {one["id"] for one in keyring.expiring_keys(now=time.time() + 200 * 365 * 86400)}
        self.assertIn("33CCB136401AFEC843A3876396A87872B7EA3737", found)


class SignedImages(GpgHome):
    IMAGE = b"image" * 300000

    def download(self, image, signature, signer=None):
        body = mock.MagicMock()
        body.__enter__.return_value = body
        body.geturl.return_value = "https://mirror.other.net/a.iso"
        body.headers = {}
        body.length = 0
        body.read.side_effect = [image[:1 << 20], image[1 << 20:], b""]
        signed = signatures.SignedDownload(signature, signer or self.primary, keys=self.keys)
        with mock.patch.object(network.urllib.request.OpenerDirector, "open", return_value=body):
            return hashes.hash_url("https://h/a.iso", signed=signed)

    def test_an_image_is_hashed_while_its_own_signature_is_checked(self):
        signature = self.gpg("--detach-sign", data=self.IMAGE, text=False).stdout
        self.assertEqual(self.download(self.IMAGE, signature), hashlib.sha256(self.IMAGE).hexdigest())

    def test_an_armored_signature_of_an_image_is_read(self):
        signature = self.gpg("--armor", "--detach-sign", data=self.IMAGE, text=False).stdout
        self.assertEqual(self.download(self.IMAGE, signature), hashlib.sha256(self.IMAGE).hexdigest())

    def test_another_image_or_a_broken_signature_is_refused(self):
        signature = self.gpg("--detach-sign", data=self.IMAGE, text=False).stdout
        for image, given in ((self.IMAGE + b"x", signature), (self.IMAGE, b"not a signature")):
            with self.assertRaisesRegex(network.SourceError, f"https://h/a.iso: not signed by {self.primary}"):
                self.download(image, given)


class FedoraKeys(GpgHome):
    """A release key the repository does not pin, read from fedoraproject.org."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.gpg("--quick-gen-key", "Fedora (46) <fedora-46-primary@fedoraproject.org>", "ed25519", "sign", "never")
        listing = cls.gpg("--with-colons", "--list-keys", "fedora-46").stdout
        cls.fedora = next(line.split(":")[9] for line in listing.splitlines() if line.startswith("fpr"))
        cls.keyring = cls.gpg("--export", cls.fedora, text=False).stdout

    def setUp(self):
        self.fetched = tempfile.TemporaryDirectory()
        patch = mock.patch.object(keyring, "FETCHED_KEYS", Path(self.fetched.name))
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(self.fetched.cleanup)

    def page(self, release, fingerprint):
        spaced = " ".join(fingerprint[i:i + 4] for i in range(0, 40, 4))
        return f"<p>Fedora {release}</p><p>ID: rsa4096/00 2026-01-01</p><p>Fingerprint: {spaced}</p>"

    def signer(self, release, page, pinned):
        return fedora.fedora_signer(release, fetch_text=lambda _: page, fetch_raw=lambda _: self.keyring, pinned=pinned)

    def test_an_unpinned_release_key_is_taken_from_the_official_page_and_keyring(self):
        self.assertEqual(self.signer("46", self.page("46", self.fedora), self.keys), self.fedora)
        self.assertTrue((Path(self.fetched.name) / f"{self.fedora}.asc").is_file())

    def test_a_pinned_key_is_used_without_reading_the_network(self):
        pinned = Path(self.fetched.name, "pinned")
        pinned.mkdir()
        (pinned / f"{self.fedora}.asc").write_bytes(self.gpg("--armor", "--export", self.fedora, text=False).stdout)
        self.assertEqual(fedora.fedora_signer("46", fetch_text=self.fail, fetch_raw=self.fail, pinned=pinned), self.fedora)

    def test_a_fingerprint_the_keyring_does_not_carry_is_refused(self):
        with self.assertRaises(network.SourceError):
            self.signer("46", self.page("46", "A" * 40), self.keys)

    def test_a_key_of_another_release_is_refused(self):
        with self.assertRaises(network.SourceError):
            self.signer("47", self.page("47", self.fedora), self.keys)


if __name__ == "__main__":
    unittest.main()
