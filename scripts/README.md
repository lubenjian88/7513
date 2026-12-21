# Scripts

`update-repository.sh` indexes `debs/` into `Packages`, `Packages.xz` and
`Release` and writes the site to `_site/`. `validate.py` checks the repository
before that happens, and `stamp-depictions.py` fills the 发布时间 / 更新时间 /
下载次数 rows of every built depiction. They run on every push to `main` and
on a daily schedule from `.github/workflows/update-repository.yml`:

```
validate.py  →  update-repository.sh  →  stamp-depictions.py  →  upload _site/  →  deploy to Pages
```

## Depiction metadata

`stamp-depictions.py _site` reads the sources under `depictions/` and writes
stamped copies into `_site/depictions/`; the committed files keep `—`
placeholders and are never rewritten.

- **发布时间 / 更新时间** come from git: the author dates of the commits that
  first added the package's `.deb` files in `debs/` (earliest and latest).
  The checkout therefore uses `fetch-depth: 0`; a shallow clone falls back to
  file mtimes.
- **下载次数** comes from a counter on the public
  [Abacus](https://abacus.jasoncameron.dev/) API, namespace
  `lubenjian88.github.io`, one key per package id (override with
  `DOWNLOAD_COUNTER_NAMESPACE` / `DOWNLOAD_COUNTER_BASE`). The web depiction
  shows the live value and bumps the counter when a 下载 button is clicked;
  the native depiction shows the value as of the last build, which is why the
  workflow also runs daily. Sileo installs straight from the package index and
  do not pass through the web page, so they are not counted.
- If git history or the counter is unreachable the affected rows fall back to
  `—` and the build still succeeds.

Never commit `Packages`, `Packages.xz`, `Release` or `_site/`; they are built
from `debs/` on every run. Pages may serve the previous index for up to ten
minutes after a push.

`Release`'s `Architectures` is read from the packages, and a package without a
`Section` fails the build rather than being filed under nothing.

## Signing

Off by default. To turn it on, add these repository secrets:

| Secret | Value |
| --- | --- |
| `GPG_PRIVATE_KEY` | the ASCII-armored secret key (`gpg --export-secret-keys --armor <id>`) |
| `GPG_KEY_ID` | the key's fingerprint or uid, passed to `--local-user` |
| `GPG_PASSPHRASE` | optional, only if the key has one |

The build then publishes `InRelease` and `Release.gpg` beside `Release`; a key
that is configured but cannot sign fails the build instead of publishing an
unsigned index quietly. Users import the public half with
`gpg --export --armor <id>` and trust it in their package manager.
