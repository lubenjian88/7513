#!/usr/bin/env python3
"""Stamp every built depiction with 发布时间 / 更新时间 / 下载次数.

Runs on the built site, after update-repository.sh and before the Pages upload:

    python3 scripts/stamp-depictions.py _site

Where the values come from:

- 发布时间 / 更新时间: author dates of the commits that first added the
  package's .deb files in debs/. 发布时间 is the earliest such commit,
  更新时间 the latest. Needs the full history (fetch-depth: 0 in CI).
- 下载次数: a counter on the public Abacus API (free, no account). The web
  depiction bumps it when one of its "下载" buttons is clicked and shows the
  live value; the native depiction shows the value as of the last build.
  The daily scheduled workflow refreshes it even when nothing was pushed.

Either source may be unreachable; the affected rows then fall back to "—"
rather than failing the deploy. The source files under depictions/ keep
placeholders and are never rewritten by this script.
"""
import datetime
import html as html_lib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from glob import glob

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEBS_DIR = os.path.join(ROOT, "debs")
DEPICTIONS_DIR = os.path.join(ROOT, "depictions")
SCRIPTS_DIR = os.path.join(ROOT, "scripts")

COUNTER_BASE = os.environ.get("DOWNLOAD_COUNTER_BASE", "https://abacus.jasoncameron.dev").rstrip("/")
COUNTER_NAMESPACE = os.environ.get("DOWNLOAD_COUNTER_NAMESPACE", "lubenjian88.github.io")
CST = datetime.timezone(datetime.timedelta(hours=8))

TITLES = ("发布时间", "更新时间", "下载次数")
PLACEHOLDER = "—"

ROW_RE = re.compile(r'<div class="row"><dt>([^<]+)</dt><dd([^>]*)>(.*?)</dd></div>')
SCRIPT_BLOCK_RE = re.compile(r"\n?<!-- stamp:script -->.*?<!-- /stamp:script -->\n?", re.S)


def load_validate():
    """Reuse validate.py's .deb control reader instead of duplicating it."""
    spec = importlib.util.spec_from_file_location("validate", os.path.join(SCRIPTS_DIR, "validate.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def debs_by_package():
    validate = load_validate()
    packages = {}
    for deb in sorted(glob(os.path.join(DEBS_DIR, "*.deb"))):
        try:
            fields = validate.read_control(deb)
        except Exception as exc:  # noqa: BLE001 - a broken deb is validate.py's job to report
            print(f"warning: {os.path.basename(deb)}: cannot read control ({exc})", file=sys.stderr)
            continue
        package = fields.get("Package")
        if package:
            packages.setdefault(package, []).append(deb)
    return packages


def added_dates(deb):
    """Return the author dates of every commit that added this .deb."""
    rel = os.path.relpath(deb, ROOT).replace(os.sep, "/")
    try:
        result = subprocess.run(
            ["git", "-c", "core.quotepath=false", "log", "--diff-filter=A", "--format=%aI", "--", rel],
            cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=60,
        )
    except Exception:  # noqa: BLE001 - git missing or timed out
        result = None
    dates = []
    if result is not None and result.returncode == 0:
        for line in result.stdout.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                dates.append(datetime.datetime.fromisoformat(line))
            except ValueError:
                continue
    if not dates:
        # Uncommitted or history-less checkout: fall back to the file's mtime.
        dates.append(datetime.datetime.fromtimestamp(os.path.getmtime(deb), tz=CST))
    return dates


def package_dates(debs):
    stamps = []
    for deb in debs:
        stamps.extend(added_dates(deb))
    if not stamps:
        return None, None
    fmt = lambda moment: moment.astimezone(CST).strftime("%Y-%m-%d %H:%M")  # noqa: E731
    return fmt(min(stamps)), fmt(max(stamps))


def fetch_downloads(package):
    url = f"{COUNTER_BASE}/get/{COUNTER_NAMESPACE}/{package}"
    request = urllib.request.Request(url, headers={"User-Agent": "lubenjian88-7513-build"})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            payload = json.load(response)
        return int(payload["value"])
    except urllib.error.HTTPError as exc:
        return 0 if exc.code == 404 else None
    except Exception:  # noqa: BLE001 - network failure must not fail the deploy
        return None


def stamp_native(source, target, values):
    with open(source, encoding="utf-8") as handle:
        data = json.load(handle)
    tabs = data.get("tabs", [])
    anchor = None
    for tab in tabs:
        views = tab.get("views") or []
        if any(isinstance(v, dict) and v.get("class") == "DepictionTableTextView" for v in views):
            anchor = (tab, views)
            break
    if anchor is None:
        if not tabs:
            raise ValueError("depiction has no tabs to hold the info rows")
        views = tabs[0].setdefault("views", [])
        anchor = (tabs[0], views)
    tab, views = anchor
    views[:] = [
        v for v in views
        if not (isinstance(v, dict) and v.get("class") == "DepictionTableTextView" and v.get("title") in TITLES)
    ]
    last = max(
        (i for i, v in enumerate(views) if isinstance(v, dict) and v.get("class") == "DepictionTableTextView"),
        default=None,
    )
    rows = [{"class": "DepictionTableTextView", "title": t, "text": values[t]} for t in TITLES]
    if last is None:
        if views and not (isinstance(views[-1], dict) and views[-1].get("class") == "DepictionSeparatorView"):
            views.append({"class": "DepictionSeparatorView"})
        views.extend(rows)
    else:
        views[last + 1:last + 1] = rows
    tab["views"] = views
    with open(target, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


def build_script(package):
    return f'''<!-- stamp:script -->
<script>
(function () {{
  var counter = "{COUNTER_BASE}";
  var namespace = "{COUNTER_NAMESPACE}";
  var key = "{package}";
  var countEl = document.getElementById("download-count");
  function render(value) {{
    if (countEl && typeof value === "number") countEl.textContent = value.toLocaleString("en-US");
  }}
  fetch(counter + "/get/" + namespace + "/" + key)
    .then(function (response) {{ return response.ok ? response.json() : null; }})
    .then(function (data) {{ if (data) render(data.value); }})
    .catch(function () {{}});
  document.addEventListener("click", function (event) {{
    var link = event.target && event.target.closest ? event.target.closest("a.download") : null;
    if (!link) return;
    fetch(counter + "/hit/" + namespace + "/" + key, {{ keepalive: true, mode: "no-cors" }}).catch(function () {{}});
    var current = countEl ? parseInt(countEl.textContent.replace(/[^0-9]/g, ""), 10) : NaN;
    if (!isNaN(current)) render(current + 1);
  }});
}})();
</script>
<!-- /stamp:script -->'''


def stamp_web(source, target, package, values):
    with open(source, encoding="utf-8") as handle:
        page = handle.read()
    page = SCRIPT_BLOCK_RE.sub("", page)

    def replace_row(match):
        title = match.group(1)
        if title not in values:
            return match.group(0)
        attrs = match.group(2)
        if title == "下载次数" and "id=" not in attrs:
            attrs += ' id="download-count"'
        return f'<div class="row"><dt>{title}</dt><dd{attrs}>{html_lib.escape(values[title])}</dd></div>'

    matches = list(ROW_RE.finditer(page))
    if not matches:
        raise ValueError("no info rows to anchor the stamped rows on")
    missing = [t for t in TITLES if not any(m.group(1) == t for m in matches)]
    page = ROW_RE.sub(replace_row, page)
    if missing:
        last = list(ROW_RE.finditer(page))[-1]
        block = ""
        for title in missing:
            attrs = ' id="download-count"' if title == "下载次数" else ""
            block += f'\n    <div class="row"><dt>{title}</dt><dd{attrs}>{html_lib.escape(values[title])}</dd></div>'
        page = page[:last.end()] + block + page[last.end():]

    script = build_script(package)
    if "</body>" in page:
        page = page.replace("</body>", script + "\n</body>", 1)
    else:
        page += "\n" + script + "\n"
    with open(target, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(page)


def main(argv):
    positional = [a for a in argv[1:] if not a.startswith("-")]
    site = os.path.abspath(positional[0]) if positional else os.path.join(ROOT, "_site")
    site_depictions = os.path.join(site, "depictions")
    if not os.path.isdir(site_depictions):
        print(f"{site_depictions} does not exist; run update-repository.sh first", file=sys.stderr)
        return 1

    packages = debs_by_package()
    names = sorted(d for d in os.listdir(DEPICTIONS_DIR) if os.path.isdir(os.path.join(DEPICTIONS_DIR, d)))
    for package in names:
        debs = packages.get(package, [])
        published, updated = package_dates(debs) if debs else (None, None)
        downloads = fetch_downloads(package) if debs else None
        values = {
            "发布时间": published or PLACEHOLDER,
            "更新时间": updated or PLACEHOLDER,
            "下载次数": f"{downloads:,}" if downloads is not None else PLACEHOLDER,
        }

        source_dir = os.path.join(DEPICTIONS_DIR, package)
        target_dir = os.path.join(site_depictions, package)
        os.makedirs(target_dir, exist_ok=True)
        for name in os.listdir(source_dir):
            src = os.path.join(source_dir, name)
            dst = os.path.join(target_dir, name)
            if os.path.isfile(src) and name not in ("depiction.json", "index.html"):
                shutil.copy2(src, dst)

        native = os.path.join(source_dir, "depiction.json")
        if os.path.isfile(native):
            stamp_native(native, os.path.join(target_dir, "depiction.json"), values)
        web = os.path.join(source_dir, "index.html")
        if os.path.isfile(web):
            stamp_web(web, os.path.join(target_dir, "index.html"), package, values)

        print(f"{package}: 发布时间 {values['发布时间']} · 更新时间 {values['更新时间']} · 下载次数 {values['下载次数']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
