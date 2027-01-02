# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 FantasmaGlad
from urllib.parse import urlsplit


SAME_PUBLISHER = (
    {"github.com", "githubusercontent.com"},
    {"infomaniak.com", "infomaniakusercontent.com"},
)


SHARED_SUFFIXES = {"github.io", "gitlab.io"}


SECOND_LEVELS = {"ac", "co", "com", "edu", "go", "gov", "ne", "net", "or", "org"}


def site_of(url):
    labels = (urlsplit(url).hostname or "").lower().split(".")
    national = len(labels[-1]) == 2 and labels[-2:-1] and labels[-2] in SECOND_LEVELS
    shared = ".".join(labels[-2:]) in SHARED_SUFFIXES
    return ".".join(labels[-3 if national or shared else -2:])


def same_site(asked, served):
    sites = {site_of(asked), site_of(served)}
    return len(sites) == 1 or any(sites <= group for group in SAME_PUBLISHER)
