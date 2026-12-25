"""Build the website: the documentation, and the browser app with only the pricing code and public runtimes."""
import argparse
import base64
import hashlib
import json
import re
import shutil
import zipfile
from html import escape
from pathlib import Path

from jlcq import params
from jlcq.reports import inline

ROOT = Path(__file__).resolve().parents[1]
SRC, DOCS = ROOT / "src/jlcq", ROOT / "docs"
WEB = SRC / "web"
SITE = "https://kovalev-org.github.io/jlc-quoter/"
RUNTIME = "<!-- browser runtime -->"
PACKAGES = {"pyodide": "0.27.7", "occt-import-js": "0.0.23"}
SUMMARY = ("What JLCPCB charges for circuit boards, their assembly and 3D printed parts, worked out from the production files "
           "without uploading them.")
PAGES = {
    "index": ("Start", "Install it, or use it in the browser"),
    "boards": ("Circuit boards", "Bare boards from Gerber or KiCad files or from numbers, all options, panels"),
    "assembly": ("Assembly", "BOM and placement files, Economic and Standard, joints, parts and their prices"),
    "prints": ("3D printed parts", "STL, STEP, OBJ and 3MF files, materials, colours, finishes, inserts, delivery"),
    "orders": ("Order files", "Boards and printed parts in one TOML file, quantities, a web page of the result"),
    "accuracy": ("Accuracy", "Measured differences from the real order forms, with dates, and what isn't covered"),
    "agents": ("Agents and scripts", "JSON output, exit codes, the window.jlcq browser interface, the local server"),
    "observations": ("Report a price", "How a real quote is recorded and compared, and when a rate changes"),
}


def documentation(dest: Path):
    """Every page as HTML and Markdown, and both files that agents look for."""
    from markdown import Markdown
    template = (DOCS / "page.html").read_text()
    app = '<hr><a href="app/">Price a board</a><a href="app/prints.html">Price a print</a>'
    full = []
    for name, (title, description) in PAGES.items():
        text = (DOCS / f"{name}.md").read_text()
        content = Markdown(extensions=["extra", "toc"]).convert(text)
        content = re.sub(r'href="(\w+)\.md(#[^"]*)?"', r'href="\1.html\2"', content)
        content = content.replace("<table>", '<div class="table"><table>').replace("</table>", "</table></div>")
        nav = "".join(f'<a href="{n}.html"{" aria-current=page" * (n == name)}>{t}</a>' for n, (t, _) in PAGES.items()) + app
        page = template
        for key, value in dict(title=f"{title} · jlc-quoter", description=escape(description), name=name, nav=nav, content=content).items():
            page = page.replace("{" + key + "}", value)
        (dest / f"{name}.html").write_text(page)
        (dest / f"{name}.md").write_text(text)
        full.append(f"<!-- {SITE}{name}.md -->\n\n{text}")
    links = "".join(f"- [{title}]({SITE}{name}.md): {description}\n" for name, (title, description) in PAGES.items())
    (dest / "llms.txt").write_text(f"""# jlc-quoter

> {SUMMARY} A command line tool with JSON output, and a browser app with a JavaScript interface. Prices in USD, without
> shipping and tax. It never places an order. Not affiliated with JLCPCB.

Quick start: `uvx --from git+https://github.com/kovalev-org/jlc-quoter@patched jlcq print part.stl --json`

## Documentation

{links}- [All of it in one file]({SITE}llms-full.txt)

## Browser app

- [Circuit boards]({SITE}app/): `window.jlcq.quote({{files: {{gerbers, bom, cpl}}}})`
- [3D printed parts]({SITE}app/prints.html): `window.jlcq.print([{{file, material, qty}}], {{to: "US"}})`
""")
    (dest / "llms-full.txt").write_text("\n\n".join(full))
    shutil.copyfile(ROOT / "assets/icon.svg", dest / "icon.svg")


def review_page():
    """A self-contained viewer with a pinned script and no external resources."""
    script = (WEB / "review.js").read_text() + "\nfunction startViewer(){\n" + (WEB / "app.js").read_text() + "\n}"
    digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    policy = f"default-src 'none'; script-src 'sha256-{digest}'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"
    html = inline("index", "app", '<script type="application/octet-stream" id="packed"></script><script>' + script + '</script>')
    return html.replace("<head>", f'''<head><meta http-equiv="Content-Security-Policy" content="{policy}">''', 1)


def browser_app(dest: Path, packages: Path):
    for name, version in PACKAGES.items():
        if json.loads((packages / name / "package.json").read_text())["version"] != version:
            raise ValueError(f"Use {name}@{version}")
    (dest / "runtime").mkdir(exist_ok=True, parents=True)
    for name in ("pyodide.js", "pyodide.asm.js", "pyodide.asm.wasm", "python_stdlib.zip", "pyodide-lock.json"):
        shutil.copyfile(packages / "pyodide" / name, dest / "runtime" / name)
    shutil.copyfile(WEB / "LICENSE-pyodide.txt", dest / "runtime/LICENSE.txt")
    (dest / "runtime/SOURCE.txt").write_text(f"Pyodide {PACKAGES['pyodide']}, MPL-2.0. "
                                             f"Source: https://github.com/pyodide/pyodide/tree/{PACKAGES['pyodide']}\n")
    shutil.copytree(packages / "occt-import-js/dist", dest / "step", dirs_exist_ok=True, ignore=shutil.ignore_patterns("*worker.js"))
    (dest / "step/SOURCE.txt").write_text(f"occt-import-js {PACKAGES['occt-import-js']}, LGPL-2.1. "
                                          f"Source: https://github.com/kovacsv/occt-import-js/tree/{PACKAGES['occt-import-js']}\n")
    for name in ("app.js", "browser.js", "prints.js", "engine.js", "style.css", "engine-worker.js"):
        shutil.copyfile(WEB / name, dest / name)
    html = (WEB / "index.html").read_text().replace(RUNTIME, '<script src="engine.js"></script><script src="browser.js"></script>')
    html = html.replace("Local workspace", "In-browser workspace").replace(
        "Component prices come from the local parts cache or the BOM.",
        "Online lookup sends only LCSC part numbers to JLCSearch. Stock may be unknown. Optionally add a local parts catalog JSON. BOM prices override catalog prices.")
    html = html.replace('accept=".zip,.kicad_pcb,.csv"', 'accept=".zip,.kicad_pcb,.csv,.json"')
    html = html.replace("<!-- lookup -->", '<label class="lookup"><input id="lookup" type="checkbox" checked> Look up LCSC parts online</label>')
    (dest / "index.html").write_text(html)
    (dest / "prints.html").write_text((WEB / "prints.html").read_text().replace(RUNTIME, '<script src="engine.js"></script>'))
    (dest / "review.html").write_text(review_page())
    with zipfile.ZipFile(dest / "engine.zip", "w", compression=zipfile.ZIP_DEFLATED) as z:
        for module in sorted(SRC.glob("*.py")):
            z.write(module, "jlcq/" + module.name)
        z.write(WEB / "browser_engine.py", "browser_engine.py")
        z.writestr("rates.json", json.dumps(params.rates()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("packages", type=Path, help="node_modules with " + " and ".join(f"{n}@{v}" for n, v in PACKAGES.items()))
    args = parser.parse_args()
    args.output.mkdir(exist_ok=True, parents=True)
    (args.output / ".nojekyll").touch()
    documentation(args.output)
    # The app was at the root once, and links to reports are still around
    (args.output / "review.html").write_text('<!doctype html><script>location.replace("app/review.html" + location.hash)</script>\n')
    browser_app(args.output / "app", args.packages)
