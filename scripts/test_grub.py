#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 FantasmaGlad
import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import grub
from catalog import network

LISTING = """
<a href="grub-2.12.tar.xz">grub-2.12.tar.xz</a>
<a href="grub-2.14.tar.xz">grub-2.14.tar.xz</a> <a href="grub-2.14.tar.xz.sig">grub-2.14.tar.xz.sig</a>
<a href="grub-2.9.tar.xz">grub-2.9.tar.xz</a> <a href="grub-2.14.1.tar.gz">grub-2.14.1.tar.gz</a>
"""


def entry_for(data):
    return {"path": "", "sha256": hashlib.sha256(data).hexdigest(), "size_bytes": len(data)}


class Listing(unittest.TestCase):
    def test_newest_xz_archive_by_number_not_text(self):
        self.assertEqual(grub.newest(LISTING), "2.14")

    def test_signatures_and_other_formats_are_ignored(self):
        self.assertEqual(grub.newest('<a href="grub-3.0.tar.xz.sig">'), None)


class Prepare(unittest.TestCase):
    def setUp(self):
        self.output = Path(tempfile.mkdtemp())
        self.source = json.loads(grub.SOURCE.read_text())

    def previous(self, files):
        folder = f"grub/{self.source['version']}/"
        names = {f"efi_{arch}": name for arch, name in grub.ARCHITECTURES.items()}
        names.update({"bios_boot": "bios/boot.img", "bios_core": "bios/core.img", "source": self.source["archive"],
                      "source_signature": self.source["archive"] + ".sig"})
        entry = {"version": self.source["version"], "released": self.source["released"],
                 "build": grub.build_id()}
        for key, name in names.items():
            if key in files:
                entry[key] = dict(entry_for(files[key]), path=folder + name)
        entry["efi"] = {arch: entry.pop(f"efi_{arch}") for arch in grub.ARCHITECTURES if f"efi_{arch}" in entry}
        bios = {key: entry.pop(f"bios_{key}") for key in ("boot", "core") if f"bios_{key}" in entry}
        if bios:
            entry["bios"] = bios
        return entry

    def test_an_entry_missing_an_architecture_is_rebuilt(self):
        previous = self.previous({"efi_x86_64": b"e", "source": b"s", "source_signature": b"g"})
        built = []
        with mock.patch.object(grub, "download") as download, \
                mock.patch.object(grub, "fetch_archive", side_effect=self.fake_archive):
            entry, error = grub.prepare(self.output, previous,
                                        build=self.builder(built))
        download.assert_not_called()
        self.assertEqual(built, [*grub.ARCHITECTURES, "bios"])
        self.assertEqual(entry["efi"]["aarch64"]["sha256"], hashlib.sha256(b"aarch64").hexdigest())
        self.assertEqual(entry["bios"]["core"]["path"], f"grub/{self.source['version']}/bios/core.img")

    def test_published_bytes_are_reused_when_nothing_changed(self):
        files = {"efi_aarch64": b"arm", "efi_riscv64": b"riscv", "efi_x86_64": b"efi", "bios_boot": b"mbr",
                 "bios_core": b"core", "source": b"tar", "source_signature": b"sig"}
        previous = self.previous(files)
        by_path = {"https://x/" + item["path"]: data for item, data in zip(grub.files(previous), files.values())}
        build = mock.Mock()
        with mock.patch.object(grub, "download", side_effect=lambda url, limit=None: by_path[url]):
            entry, error = grub.prepare(self.output, previous, published="https://x/", build=build)
        self.assertEqual(entry, previous)
        build.assert_not_called()
        self.assertEqual((self.output / previous["efi"]["x86_64"]["path"]).read_bytes(), b"efi")

    def test_a_tampered_published_file_is_rebuilt(self):
        files = {"efi_aarch64": b"arm", "efi_riscv64": b"riscv", "efi_x86_64": b"efi", "bios_boot": b"mbr",
                 "bios_core": b"core", "source": b"tar", "source_signature": b"sig"}
        previous = self.previous(files)
        served = lambda url, limit=None: b"other" if url.endswith("EFI") else files["source"]
        built = []
        with mock.patch.object(grub, "download", side_effect=served), \
                mock.patch.object(grub, "fetch_archive", side_effect=self.fake_archive):
            entry, error = grub.prepare(self.output, previous, published="https://x/",
                                 build=self.builder(built, b"new"))
        self.assertEqual(built, [*grub.ARCHITECTURES, "bios"])
        self.assertEqual(entry["efi"]["x86_64"]["sha256"], hashlib.sha256(b"new").hexdigest())
        self.assertEqual(entry["efi"]["aarch64"]["path"], f"grub/{self.source['version']}/BOOTAA64.EFI")

    def test_a_new_build_id_rebuilds(self):
        previous = dict(self.previous({"efi_x86_64": b"e", "source": b"s", "source_signature": b"g"}),
                        build="0" * 16)
        with mock.patch.object(grub, "download") as download, \
                mock.patch.object(grub, "fetch_archive", side_effect=self.fake_archive):
            entry, error = grub.prepare(self.output, previous, build=self.builder(data=b"x"))
        download.assert_not_called()
        self.assertEqual(entry["build"], grub.build_id())
        self.assertEqual(entry["source"]["sha256"], hashlib.sha256(b"archive").hexdigest())

    def test_a_failed_build_keeps_the_published_one(self):
        files = {"efi_aarch64": b"arm", "efi_riscv64": b"riscv", "efi_x86_64": b"efi", "bios_boot": b"mbr",
                 "bios_core": b"core", "source": b"tar", "source_signature": b"sig"}
        previous = dict(self.previous(files), build="0" * 16)
        by_path = {"https://x/" + item["path"]: data for item, data in zip(grub.files(previous), files.values())}
        with mock.patch.object(grub, "download", side_effect=lambda url, limit=None: by_path[url]), \
                mock.patch.object(grub, "fetch_archive", side_effect=OSError("mirror missing")):
            entry, error = grub.prepare(self.output, previous, published="https://x/")
        self.assertEqual(entry, previous)
        self.assertIn("mirror missing", error)

    def builder(self, built=None, data=None):
        def build(archive, arch, path):
            if built is not None:
                built.append(arch)
            payload = arch.encode() if data is None else data
            if arch == "bios":
                path.mkdir(parents=True, exist_ok=True)
                (path / "boot.img").write_bytes(payload)
                (path / "core.img").write_bytes(payload)
            else:
                path.write_bytes(payload)
        return build

    def fake_archive(self, source, folder):
        (folder / source["archive"]).write_bytes(b"archive")
        (folder / (source["archive"] + ".sig")).write_bytes(b"signature")


class Status(unittest.TestCase):
    def test_a_checked_entry_is_ok_and_names_its_urls(self):
        output = Path(tempfile.mkdtemp())
        files = {"efi_x86_64": b"efi", "bios_boot": b"mbr", "bios_core": b"core", "source": b"tar",
                 "source_signature": b"sig"}
        entry = {"version": "2.14", "released": "2026-01-14", "build": "b"}
        for key, data in files.items():
            (output / key).write_bytes(data)
            entry[key] = dict(entry_for(data), path=key)
        entry["efi"] = {"x86_64": entry.pop("efi_x86_64")}
        entry["bios"] = {"boot": entry.pop("bios_boot"), "core": entry.pop("bios_core")}
        with mock.patch.object(grub, "verify_signature", return_value="2026-01-14"):
            report = grub.status_report(entry, output, None, "2026-11-09", published="https://c/")
        self.assertEqual((report["status"], report["signed"]), ("ok", "2026-01-14"))
        self.assertEqual(report["efi"]["x86_64"]["url"], "https://c/efi_x86_64")
        self.assertEqual(report["bios"]["core"]["url"], "https://c/bios_core")
        (output / "bios_core").write_bytes(b"other")
        report = grub.status_report(entry, output, None, "2026-11-09", published="https://c/")
        self.assertEqual(report["status"], "failed")

    def test_a_bad_signature_is_failed(self):
        output = Path(tempfile.mkdtemp())
        entry = {"version": "2.14", "released": "2026-01-14", "build": "b"}
        for key in ("efi_x86_64", "source", "source_signature"):
            (output / key).write_bytes(b"x")
            entry[key] = dict(entry_for(b"x"), path=key)
        entry["efi"] = {"x86_64": entry.pop("efi_x86_64")}
        report = grub.status_report(entry, output, None, "2026-11-09")
        self.assertEqual((report["status"], report["signature_verified"]), ("failed", False))

    def test_no_entry_is_missing(self):
        report = grub.status_report(None, Path("."), "mirrors missing", "2026-11-09")
        self.assertEqual((report["status"], report["error"]), ("missing", "mirrors missing"))


class Archive(unittest.TestCase):
    def test_a_hash_different_from_the_source_is_refused_before_the_signature(self):
        source = {"archive": "grub-2.14.tar.xz", "mirrors": ["https://m/"], "sha256": "0" * 64,
                  "signer": "X"}
        with mock.patch.object(grub, "download", return_value=b"data"), \
                mock.patch.object(grub, "verify_signature") as verify:
            with self.assertRaises(grub.GrubError):
                grub.fetch_archive(source, Path(tempfile.mkdtemp()))
        verify.assert_not_called()

    def test_a_mirror_refused_by_the_network_layer_gives_way_to_the_next(self):
        source = {"archive": "grub-2.14.tar.xz", "mirrors": ["https://a/", "https://b/"],
                  "sha256": hashlib.sha256(b"tar").hexdigest(), "signer": "X"}

        def served(url, limit=None):
            if url.startswith("https://a/"):
                raise network.SourceError(f"{url}: redirected out of https")
            return b"sig" if url.endswith(".sig") else b"tar"

        work = Path(tempfile.mkdtemp())
        with mock.patch.object(grub, "fetch_bytes", side_effect=served), \
                mock.patch.object(grub, "verify_signature"):
            grub.fetch_archive(source, work)
        self.assertEqual((work / "grub-2.14.tar.xz").read_bytes(), b"tar")

    def test_a_published_file_refused_by_the_network_layer_is_a_grub_error(self):
        with mock.patch.object(grub, "fetch_bytes", side_effect=network.SourceError("https://x/: larger than 4 bytes")):
            with self.assertRaisesRegex(grub.GrubError, "larger than 4 bytes"):
                grub.download("https://x/")


class Watch(unittest.TestCase):
    """On a copy of sources/grub.json: the versioned file is never written by a test."""

    def setUp(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        self.source = folder / "grub.json"
        self.source.write_text(grub.SOURCE.read_text())
        patch = mock.patch.object(grub, "SOURCE", self.source)
        patch.start()
        self.addCleanup(patch.stop)
        self.original = self.source.read_text()

    def test_a_newer_signed_release_updates_the_source(self):
        listing = LISTING.replace("2.12", "2.16")
        served = lambda url, limit=None: listing.encode() if url.endswith("/") else b"new"
        with mock.patch.object(grub, "verify_signature", return_value="2026-07-01"):
            self.assertEqual(grub.watch(served), "2.16")
        source = json.loads(self.source.read_text())
        self.assertEqual((source["version"], source["released"]), ("2.16", "2026-07-01"))
        self.assertEqual(source["sha256"], hashlib.sha256(b"new").hexdigest())

    def test_nothing_newer_changes_nothing(self):
        self.assertIsNone(grub.watch(lambda url, limit=None: LISTING.encode()))
        self.assertEqual(self.source.read_text(), self.original)

    def test_an_unsigned_release_is_refused(self):
        listing = LISTING.replace("2.12", "2.16")
        served = lambda url, limit=None: listing.encode() if url.endswith("/") else b"new"
        with self.assertRaises(grub.GrubError):
            grub.watch(served)
        self.assertEqual(self.source.read_text(), self.original)


if __name__ == "__main__":
    unittest.main()
