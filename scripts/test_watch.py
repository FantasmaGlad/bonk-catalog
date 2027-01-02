#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 FantasmaGlad
import unittest

from catalog import network, sources, watch
from fixtures import BARE_SOURCE, HASH_A, SOURCE


def updates(followed, pages, images=()):
    def fetch(url):
        if url not in pages:
            raise OSError("404")
        return pages[url]

    def probe(source):
        return sources.resolve(
            source, fetch=fetch, fetch_raw=lambda url: fetch(url).encode(), stat=lambda _: (5, "2026-01-02"),
            verify=lambda data, *_: data, compute=lambda *_, **__: HASH_A,
        )

    return watch.newer_releases(followed, images, fetch, probe)


def sums(*names):
    return "".join(f"{HASH_A}  {name}\n" for name in names)


def folders(*names):
    return "".join(f'<a href="{name}/">{name}</a>' for name in names)


class Newer(unittest.TestCase):
    def sources(self):
        return [
            dict(SOURCE, id=f"u-{v}", base=f"https://example.org/{v}/", pattern=SOURCE["pattern"].replace(r"26\.04", v.replace(".", r"\.")))
            for v in ("24.04", "26.04")
        ]

    def test_a_published_newer_release_is_reported(self):
        pages = {
            "https://example.org/": folders("22.04", "24.04", "26.04", "26.10", "27.04"),
            "https://example.org/26.10/SHA256SUMS": sums("ubuntu-26.10-desktop-amd64.iso"),
        }
        self.assertEqual(
            updates(self.sources(), pages),
            [{"family": "ubuntu", "version": "26.10", "where": "https://example.org/26.10/"}],
        )

    def test_an_alpha_a_beta_or_a_candidate_is_never_reported(self):
        for name in ("ubuntu-27.04-beta-desktop-amd64.iso", "ubuntu-27.04-desktop-amd64.iso.rc1"):
            pages = {"https://example.org/": folders("26.04", "27.04"), "https://example.org/27.04/SHA256SUMS": sums(name)}
            self.assertEqual(updates(self.sources(), pages), [], name)
        named = dict(SOURCE, base="https://example.org/8.3/", pattern=r"x-([\w.-]+)\.iso")
        for name in ("x-9.0-alpha.iso", "x-9.0-beta2.iso", "x-9.0-rc1.iso", "x-9.0_RC.iso", "x-9.0-preview.iso"):
            pages = {"https://example.org/": folders("8.3", "9.0"), "https://example.org/9.0/SHA256SUMS": sums(name)}
            self.assertEqual(updates([named], pages), [], name)

    def test_point_releases_and_old_archives_are_not_newer(self):
        followed = self.sources() + [
            dict(SOURCE, id="old", base="https://old.example.org/18.04/", pattern=r"ubuntu-(18\.04)-desktop-amd64\.iso")
        ]
        pages = {
            "https://example.org/": folders("26.04", "26.04.1"),
            "https://example.org/26.04.1/SHA256SUMS": sums("ubuntu-26.04.1-desktop-amd64.iso"),
            "https://old.example.org/": folders("18.04", "24.04"),
            "https://old.example.org/24.04/SHA256SUMS": sums("ubuntu-24.04-desktop-amd64.iso"),
        }
        self.assertEqual(updates(followed, pages), [])

    def test_a_shared_listing_is_read_once(self):
        followed = [dict(SOURCE, id=f"1-{a}", base="https://example.org/1.0/", sums=f"SUMS-{a}") for a in ("amd64", "arm64")]
        seen = []
        watch.newer_releases(followed, (), lambda url: seen.append(url) or folders("1.0"), self.fail)
        self.assertEqual(seen, ["https://example.org/"])

    def test_an_unreadable_listing_reports_nothing(self):
        self.assertEqual(updates(self.sources(), {}), [])

    def test_a_listing_refused_by_the_network_layer_reports_nothing(self):
        def fetch(url):
            raise network.SourceError(f"{url}: redirected out of https")

        self.assertEqual(watch.newer_releases(self.sources(), (), fetch, self.fail), [])


class Corrections(unittest.TestCase):
    def test_a_correction_of_a_frozen_folder_is_reported(self):
        source = dict(SOURCE, family="m", base="https://m/4.0.8/", pattern=r"m-(4\.\d+\.\d+)\.img")
        pages = {"https://m/": folders("4.0", "4.0.7", "4.0.8", "4.0.9", "4.0.10")}
        pages |= {f"https://m/{v}/SHA256SUMS": sums(f"m-{v}.img") for v in ("4.0.9", "4.0.10")}
        self.assertEqual([u["version"] for u in updates([source], pages)], ["4.0.9", "4.0.10"])

    def test_a_correction_of_an_older_line_is_reported(self):
        followed = [dict(SOURCE, id=v, family="mint", base=f"https://m/{v}/", pattern=r"m-([\d.]+)\.iso") for v in ("22.2", "22.3", "27")]
        pages = {"https://m/": folders("22.2", "22.3", "22.4", "27")}
        pages |= {"https://m/22.4/SHA256SUMS": sums("m-22.4.iso")}
        self.assertEqual([u["version"] for u in updates(followed, pages)], ["22.4"])

    def test_a_version_set_aside_with_its_reason_is_not_reported(self):
        source = dict(SOURCE, family="m", base="https://m/4.0.8/", pattern=r"m-(4\.\d+\.\d+)\.img", skipped={"4.0.9": "does not start"})
        pages = {"https://m/": folders("4.0.9", "4.0.10")}
        pages |= {f"https://m/{v}/SHA256SUMS": sums(f"m-{v}.img") for v in ("4.0.9", "4.0.10")}
        self.assertEqual([u["version"] for u in updates([source], pages)], ["4.0.10"])


class PagesAndLatest(unittest.TestCase):
    def test_a_release_frozen_in_a_latest_address_is_reported(self):
        source = dict(
            BARE_SOURCE, latest="https://c/nixos-26.05/latest-nixos.iso", releases="https://site/download",
            pattern=r"(?P<url>https://\S+-(?P<version>26.05\.\d+)\.iso)", hash_suffix=".sha256",
        )
        asked = []

        def probe(candidate):
            asked.append((candidate["latest"], candidate["pattern"]))
            return {"url": "https://c/nixos-26.11/nixos-26.11.3.iso"}

        found = watch.newer_releases([source], (), {"https://site/download": '<a href="https://c/nixos-26.11/l.iso">'}.__getitem__, probe)
        self.assertEqual(found, [{"family": "f", "version": "26.11", "where": "https://c/nixos-26.11/"}])
        self.assertEqual(asked, [("https://c/nixos-26.11/latest-nixos.iso", r"(?P<url>https://\S+-(?P<version>26.11\.\d+)\.iso)")])

    def test_a_release_frozen_in_a_page_address_is_reported(self):
        source = dict(
            BARE_SOURCE, page="https://r/openEuler-24.03-LTS-SP4/ISO/", url_prefix="https://r/openEuler-24.03-LTS-SP4/ISO/",
            pattern=r'"(?P<url>openEuler-(?P<version>24\.03-LTS-SP4)-dvd\.iso)"', hash_suffix=".sha256sum",
        )
        folder = "https://r/openEuler-24.03-LTS-SP5/ISO/"
        pages = {
            "https://r/": folders("openEuler-24.03-LTS-SP4", "openEuler-24.03-LTS-SP5"),
            folder: '"openEuler-24.03-LTS-SP5-dvd.iso"',
            folder + "openEuler-24.03-LTS-SP5-dvd.iso.sha256sum": sums("openEuler-24.03-LTS-SP5-dvd.iso"),
        }
        self.assertEqual(
            updates([source], pages), [{"family": "f", "version": "24.03-LTS-SP5", "where": "https://r/openEuler-24.03-LTS-SP5/"}]
        )

    def test_a_release_the_page_names_beside_a_frozen_pattern_is_reported(self):
        source = dict(BARE_SOURCE, page="https://p/images/", url_prefix="https://p/images/",
                      pattern=r'"(?P<url>t_(?P<version>12(?:\.\d+)*)_amd64\.iso)"')
        page = '"t_11.0_amd64.iso" "t_12.0_amd64.iso" "t_13.0-beta_amd64.iso" "t_13.0_arm64.iso" "t_12.1_amd64.iso"'
        images = [{"id": "r", "family": "f", "version": "12.0"}]
        self.assertEqual(
            updates([source], {"https://p/images/": page}, images),
            [{"family": "f", "version": "12.1", "where": "https://p/images/"}],
        )
        self.assertEqual(updates([source], {"https://p/images/": page}, images + [{"id": "x", "family": "f", "version": "12.1"}]), [])

    def test_a_hash_file_naming_a_later_release_is_reported(self):
        source = dict(SOURCE, base="https://p/current/", pattern=r"d-(12\.\d+)\.iso")
        pages = {"https://p/current/SHA256SUMS": sums("d-12.9.iso", "d-13.1.iso", "d-14.0-rc1.iso")}
        images = [{"id": SOURCE["id"], "family": "ubuntu", "version": "12.9"}]
        self.assertEqual([u["version"] for u in updates([source], pages, images)], ["13.1"])

    def test_a_source_that_already_takes_the_highest_version_is_not_asked_again(self):
        images = [{"id": SOURCE["id"], "family": "ubuntu", "version": "2026.4"}, {"id": "r", "family": "f", "version": "26.11"}]
        listed = dict(SOURCE, base="https://p/current/", pattern=r"k-(\d{4}\.\d+)-amd64\.iso")
        page = dict(BARE_SOURCE, page="https://p/list/", url_prefix="https://p/list/", pattern=r'"(?P<url>a_(?P<version>[\d.]+)\.iso)"')
        asked = []
        fetch = lambda url: asked.append(url) or '"a_26.11.iso" "a_26.12.iso"'
        self.assertEqual(watch.newer_releases([listed, dict(page, newest=True)], images, fetch), [])
        self.assertEqual(asked, [])
        self.assertEqual([u["version"] for u in watch.newer_releases([page], images, fetch)], ["26.12"])

    def test_only_a_pattern_open_to_every_version_takes_the_highest(self):
        page = {"page": "https://p/list/"}
        for source, version, expected in (
            ({}, r"[\d.]+", True), ({}, r"\d{4}\.\d+", True), ({}, r"\d{1,2}", True), ({}, r"12\.\d+", False), ({}, r"[0-9.]+", False),
            (page, r"[\d.]+", False), (dict(page, newest=True), r"[\d.]+", True), (dict(page, newest=True), r"12\.\d+", False),
        ):
            with self.subTest(source=source, version=version):
                self.assertEqual(bool(watch.takes_highest(source, version)), expected)

    def test_a_preview_the_pattern_lets_through_is_never_reported(self):
        images = [{"id": SOURCE["id"], "family": "ubuntu", "version": "12.9"}, {"id": "r", "family": "f", "version": "12.9"}]
        listed = dict(SOURCE, base="https://p/current/", pattern=r"d-(12\.\d+)[\w-]*\.iso")
        page = dict(BARE_SOURCE, page="https://p/images/", url_prefix="https://p/images/", pattern=r'"(?P<url>d-(?P<version>12\.\d+)[\w-]*\.iso)"')
        for preview in ("beta", "rc1", "alpha2", "testing"):
            names = ("d-12.9.iso", f"d-13.0-{preview}.iso")
            pages = {"https://p/current/SHA256SUMS": sums(*names), "https://p/images/": "".join(f'"{name}"' for name in names)}
            self.assertEqual(updates([listed, page], pages, images), [], preview)
        pages = {"https://p/current/SHA256SUMS": sums("d-13.0-dvd.iso"), "https://p/images/": '"d-13.0-dvd.iso"'}
        self.assertEqual([u["version"] for u in updates([listed, page], pages, images)], ["13.0", "13.0"])


class NewerNamed(unittest.TestCase):
    SOURCE = {
        "id": "fedora-45-workstation-x86_64", "family": "fedora", "name": "Fedora", "channel": "stable",
        "arch": "x86_64", "homepage": "https://h/",
        "base": "https://m/releases/45/Workstation/x86_64/iso/",
        "listing": "https://dl/releases/45/Workstation/x86_64/iso/",
        "sums_pattern": r"Fedora-Workstation-45-[\d.]+-x86_64-CHECKSUM",
        "pattern": r"Fedora-Workstation-Live-(45-[\d.]+)\.x86_64\.iso",
    }

    def test_a_release_named_in_its_hash_file_is_reported(self):
        pages = {
            "https://dl/releases/": folders("44", "45", "46", "47"),
            "https://dl/releases/46/Workstation/x86_64/iso/": "Fedora-Workstation-46-1.2-x86_64-CHECKSUM",
            "https://m/releases/46/Workstation/x86_64/iso/Fedora-Workstation-46-1.2-x86_64-CHECKSUM":
                sums("Fedora-Workstation-Live-46-1.2.x86_64.iso"),
            "https://dl/releases/47/Workstation/x86_64/iso/": "nothing yet",
        }
        self.assertEqual(
            updates([self.SOURCE], pages), [{"family": "fedora", "version": "46", "where": "https://dl/releases/46/"}]
        )

    def test_a_point_release_of_a_followed_major_is_not_news(self):
        source = dict(SOURCE, id="alma", family="alma", base="https://r/10/isos/x86_64/", pattern=r"a-([\d.]+)\.iso")
        pages = {"https://r/": folders("10", "10.2"), "https://r/10.2/isos/x86_64/SHA256SUMS": sums("a-10.2.iso")}
        self.assertEqual(updates([source], pages), [])

    def test_an_archived_release_reports_nothing(self):
        source = dict(SOURCE, id="d11", family="d", channel="archive", base="https://d/archive/11.11.0/amd64/", pattern=r"d-([\d.]+)\.iso")
        pages = {"https://d/archive/": folders("11.11.0", "12.0.0"), "https://d/archive/12.0.0/amd64/SHA256SUMS": sums("d-12.0.0.iso")}
        self.assertEqual(updates([source], pages), [])

    def test_a_release_number_inside_a_word_is_left_alone(self):
        self.assertEqual(watch.with_release("Rocky-8-x86_64-CHECKSUM", "8", "9"), "Rocky-9-x86_64-CHECKSUM")
        self.assertEqual(watch.with_release(r"o-24\.03-SP4-x86_64", "4", "5", "SP"), r"o-24\.03-SP5-x86_64")


if __name__ == "__main__":
    unittest.main()
