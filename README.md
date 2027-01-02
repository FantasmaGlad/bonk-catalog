<p align="center">
  <img src="docs/icons/bonk.png" width="96" height="96" alt="Bonk">
</p>

<h1 align="center">bonk-catalog</h1>

<p align="center">
  The signed list of bootable images offered by Bonk.
</p>

<p align="center">
  <a href="https://catalog.bonk-os.app">catalog.bonk-os.app</a>,
  <a href="https://catalog.bonk-os.app/v2/catalog.json">catalog.json</a>,
  <a href="https://bonk-os.app/images/">Systems</a>
</p>

<p align="center">
  <img src="docs/icons/gitlab.svg" width="16" height="16" valign="middle" alt="GitLab">&nbsp;Backup copy: <a href="https://gitlab.com/FantasmaGlad/bonk-catalog">gitlab.com/FantasmaGlad/bonk-catalog</a>
</p>

<p align="center">
  <a href="https://github.com/FantasmaGlad/bonk-catalog/actions/workflows/publish.yml"><img src="https://github.com/FantasmaGlad/bonk-catalog/actions/workflows/publish.yml/badge.svg?branch=main" alt="Publish"></a>
</p>

## Files

| File | Content |
| :--- | :--- |
| [`v2/catalog.json`](https://catalog.bonk-os.app/v2/catalog.json) | systems, versions, links, SHA-256 hashes |
| [`v2/catalog.json.sig`](https://catalog.bonk-os.app/v2/catalog.json.sig) | Ed25519 signature, checked by Bonk with its built-in keys |
| [`grub.json`](https://catalog.bonk-os.app/grub.json) | GRUB of the vault: UEFI and BIOS images, GNU source and signature |

## Sources

No image is hosted. Every 6 hours, links and hashes are read from each publisher; a hash comes from a list or an image signed by the publisher, checked against its key pinned in `keys/publishers/`, or from the publisher's own site. An image whose file is gone or changed at the publisher is removed at the next reading; a changed one returns only with a new hash, or once its file gives the published one. While the publisher cannot be reached, it is kept 30 days at most. The catalog expires 14 days after publication. Each week, the `bench` workflow starts representative images under QEMU and writes the proofs to the `proofs` branch, which publication reads into the catalog.

GRUB is built from the signed GNU archive named in [`sources/grub.json`](sources/grub.json), under the GPL-3.0-or-later, its source published next to it.

## License

MIT: [LICENSE](LICENSE). The keys and the logos of others stay under the terms of their owners; the use of the name and the logo of Bonk as a mark is [reserved](https://github.com/FantasmaGlad/Bonk/blob/main/docs/TRADEMARK.md).

Report a vulnerability as described in [SECURITY.md](docs/SECURITY.md). Contributions: [CONTRIBUTING.md](docs/CONTRIBUTING.md). Conduct: [CODE_OF_CONDUCT.md](docs/CODE_OF_CONDUCT.md).

## Related

| Repository | Website | Content |
| :--- | :--- | :--- |
| <img src="docs/icons/bonk.png" width="20" height="20" valign="middle" alt="Bonk">&nbsp;**[Bonk](https://github.com/FantasmaGlad/Bonk)** |  | application |
| <img src="docs/icons/bonk.png" width="20" height="20" valign="middle" alt="BonkWeb">&nbsp;**[BonkWeb](https://github.com/FantasmaGlad/BonkWeb)** | [bonk-os.app](https://bonk-os.app) | website |
| <img src="docs/icons/bonk.png" width="20" height="20" valign="middle" alt="bonk-catalog">&nbsp;**[bonk-catalog](https://github.com/FantasmaGlad/bonk-catalog)** | [catalog.bonk-os.app](https://catalog.bonk-os.app) | image catalog |
| <img src="docs/icons/linux.svg" width="20" height="20" valign="middle" alt="bonk-packages">&nbsp;**[bonk-packages](https://github.com/FantasmaGlad/bonk-packages)** | [packages.bonk-os.app](https://packages.bonk-os.app) | package repositories |
| <img src="docs/icons/homebrew.svg" width="20" height="20" valign="middle" alt="homebrew-bonk">&nbsp;**[homebrew-bonk](https://github.com/FantasmaGlad/homebrew-bonk)** | [packages.bonk-os.app](https://packages.bonk-os.app/#homebrew) | Homebrew tap |
| <img src="docs/icons/gentoo.svg" width="20" height="20" valign="middle" alt="bonk-overlay">&nbsp;**[bonk-overlay](https://github.com/FantasmaGlad/bonk-overlay)** | [packages.bonk-os.app](https://packages.bonk-os.app/#portage) | Gentoo overlay |
| <img src="docs/icons/bonk.png" width="20" height="20" valign="middle" alt="bonk-security">&nbsp;**[bonk-security](https://github.com/FantasmaGlad/bonk-security)** | [security.bonk-os.app](https://security.bonk-os.app) | security site |
| <img src="docs/icons/bonk-collaboration.png" width="20" height="20" valign="middle" alt="bonk-collaboration">&nbsp;**[bonk-collaboration](https://github.com/FantasmaGlad/bonk-collaboration)** | [docs.bonk-os.app](https://docs.bonk-os.app) | project documentation |
| <img src="docs/icons/discord.svg" width="20" height="20" valign="middle" alt="BonkDiscord">&nbsp;**[BonkDiscord](https://github.com/FantasmaGlad/BonkDiscord)** | [discord.bonk-os.app](https://discord.bonk-os.app) | Discord bot |
