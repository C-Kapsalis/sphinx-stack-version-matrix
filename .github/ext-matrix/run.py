"""Extension load test for the Sphinx Stack docs.

For each extension: copy docs/ to a scratch dir, append the extension (plus the
minimum config it needs to load) to conf.py, and build with the same flags RTD
uses (-T -W --keep-going, dirhtml) plus the latex builder. Then one build with
every extension that passed alone, and one with all of them.

Writes results.json and a Markdown table to $GITHUB_STEP_SUMMARY.
"""
import importlib
import importlib.metadata as md
import json
import os
import shutil
import subprocess
import sys
import tempfile

import sphinx

DOCS = os.path.abspath("docs")
PY = sys.executable

BUILTIN = [
    "sphinx.ext.apidoc", "sphinx.ext.autodoc", "sphinx.ext.autosectionlabel",
    "sphinx.ext.autosummary", "sphinx.ext.coverage", "sphinx.ext.doctest",
    "sphinx.ext.duration", "sphinx.ext.extlinks", "sphinx.ext.githubpages",
    "sphinx.ext.graphviz", "sphinx.ext.ifconfig", "sphinx.ext.imgconverter",
    "sphinx.ext.inheritance_diagram", "sphinx.ext.intersphinx", "sphinx.ext.linkcode",
    "sphinx.ext.imgmath", "sphinx.ext.mathjax", "sphinx.ext.napoleon",
    "sphinx.ext.todo", "sphinx.ext.viewcode",
]

# distribution -> candidate extension modules (first importable one with setup() wins)
THIRD = {
    "sphinx-last-updated-by-git": ["sphinx_last_updated_by_git"],
    "sphinx-notfound-page": ["notfound.extension"],
    "sphinx-tabs": ["sphinx_tabs.tabs"],
    "sphinx-filtered-toctree": ["sphinx_filtered_toctree"],
    "sphinx-contributor-listing": ["sphinx_contributor_listing"],
    "sphinx-ubuntu-images": ["sphinx_ubuntu_images"],
    "sphinx-reredirects": ["sphinx_reredirects"],
    "sphinxcontrib-mermaid": ["sphinxcontrib.mermaid"],
    "sphinx-structured-toc": ["sphinx_structured_toc"],
    "sphinx-copybutton": ["sphinx_copybutton"],
    "sphinx-new-tab-link": ["sphinx_new_tab_link"],
    "sphinx-tags": ["sphinx_tags"],
    "sphinx-hoverxref": ["hoverxref.extension"],
    "sphinxcontrib-lightbox2": ["sphinxcontrib.lightbox2"],
    "sphinx-unified-search": ["sphinx_unified_search"],
    "sphinx-prompt": ["sphinx_prompt", "sphinx-prompt"],
    "matplotlib": ["matplotlib.sphinxext.plot_directive"],
    "nbsphinx": ["nbsphinx"],
    "sphinx-autoapi": ["autoapi.extension", "autoapi"],
    "sphinx-favicon": ["sphinx_favicon"],
    "sphinxcontrib-httpdomain": ["sphinxcontrib.httpdomain"],
    "sphinxemoji": ["sphinxemoji.sphinxemoji"],
}
# libraries, not extensions: installed only
LIBS = ["pyyaml", "gitpython"]

# minimum config some extensions need just to load; recorded in the results
NEEDS = {
    "sphinx.ext.linkcode": "\ndef linkcode_resolve(domain, info):\n    return None\n",
    "autoapi.extension": "\nautoapi_dirs = ['_autoapi_dummy']\n",
    "autoapi": "\nautoapi_dirs = ['_autoapi_dummy']\n",
}
# myst-parser feature that needs linkify-it-py
MYST_LINKIFY = "\nmyst_enable_extensions = list(globals().get('myst_enable_extensions', [])) + ['linkify']\n"


def resolve_module(cands):
    for m in cands:
        try:
            mod = importlib.import_module(m)
        except Exception as e:  # noqa: BLE001
            last = f"{type(e).__name__}: {e}"
            continue
        if hasattr(mod, "setup"):
            return m, None
        last = f"{m} has no setup()"
    return None, last


CONF = os.path.join(DOCS, "conf.py")
CONF_ORIG = open(CONF).read()
GENERATED = ["_autoapi_dummy", "autoapi", "_tags", "_build"]


def build(exts, extra_conf=""):
    # Build inside the real git checkout (sphinx-last-updated-by-git, which
    # Ulwazi uses when installed, needs git history), then restore conf.py.
    tmp = tempfile.mkdtemp(prefix="extm-")
    os.makedirs(os.path.join(DOCS, "_autoapi_dummy", "dummy_pkg"), exist_ok=True)
    with open(os.path.join(DOCS, "_autoapi_dummy", "dummy_pkg", "__init__.py"), "w") as f:
        f.write('"""Dummy package for the autoapi load test."""\n\nVALUE = 1\n')
    conf = "\n# --- ext-matrix additions ---\n"
    conf += "exclude_patterns = list(exclude_patterns) + ['_autoapi_dummy']\n"
    for e in exts:
        conf += f"extensions.append({e!r})\n"
        conf += NEEDS.get(e, "")
    conf += extra_conf
    out = {}
    try:
        with open(CONF, "w") as f:
            f.write(CONF_ORIG + conf)
        for builder, cmd in (
            ("dirhtml", [PY, "-m", "sphinx", "-T", "-W", "--keep-going", "-b", "dirhtml",
                         "-d", f"{tmp}/doctrees", ".", f"{tmp}/html"]),
            ("latex", [PY, "-m", "sphinx", "-T", "-W", "--keep-going", "-b", "latex",
                       "-d", f"{tmp}/doctrees", ".", f"{tmp}/latex"]),
        ):
            r = subprocess.run(cmd, cwd=DOCS, capture_output=True, text=True, timeout=900)
            lines = (r.stdout + r.stderr).splitlines()
            probs = [l.strip() for l in lines if any(k in l for k in ("WARNING", "ERROR", "Error", "Exception", "error:"))]
            out[builder] = {"rc": r.returncode, "problems": probs[:15],
                            "tail": lines[-8:] if r.returncode else []}
    finally:
        with open(CONF, "w") as f:
            f.write(CONF_ORIG)
        for g in GENERATED:
            shutil.rmtree(os.path.join(DOCS, g), ignore_errors=True)
        shutil.rmtree(tmp, ignore_errors=True)
    return out


def ok(res):
    return all(v["rc"] == 0 for v in res.values())


results = {"python": sys.version, "sphinx": sphinx.__version__, "builtin": {}, "third": {},
           "libs": {}, "baseline": None, "combined_passing": None, "combined_all": None}

results["baseline"] = build([])

loadable = []
for ext in BUILTIN:
    mod, err = resolve_module([ext])
    if not mod:
        results["builtin"][ext] = {"import": err}
        continue
    r = build([ext])
    results["builtin"][ext] = {"module": ext, "build": r}
    loadable.append(ext)

for dist, cands in THIRD.items():
    try:
        ver = md.version(dist)
    except md.PackageNotFoundError:
        results["third"][dist] = {"import": "not installed"}
        continue
    mod, err = resolve_module(cands)
    if not mod:
        results["third"][dist] = {"version": ver, "import": err}
        continue
    r = build([mod])
    results["third"][dist] = {"version": ver, "module": mod, "build": r}
    loadable.append(mod)

for lib in LIBS:
    try:
        results["libs"][lib] = md.version(lib)
    except md.PackageNotFoundError:
        results["libs"][lib] = None
try:
    results["libs"]["linkify-it-py"] = md.version("linkify-it-py")
    results["myst_linkify"] = build([], MYST_LINKIFY)
except md.PackageNotFoundError:
    results["myst_linkify"] = "linkify-it-py not installed"

passing = [e for e in BUILTIN if ok(results["builtin"].get(e, {}).get("build", {"x": {"rc": 1}}))]
passing += [v["module"] for v in results["third"].values() if "build" in v and ok(v["build"])]
results["passing_alone"] = passing
results["combined_passing"] = build(passing, MYST_LINKIFY)
results["combined_all"] = build(loadable, MYST_LINKIFY)

json.dump(results, open("ext-results.json", "w"), indent=1)


def cell(entry):
    if "import" in entry:
        return f"import fails: {entry['import'][:90]}"
    b = entry["build"]
    s = " / ".join(f"{k} {'ok' if v['rc'] == 0 else 'FAIL'}" for k, v in b.items())
    first = next((p for v in b.values() for p in v["problems"]), "")
    return s + (f" — {first[:140]}" if first and not ok(b) else "")


md_lines = [f"## Extension load test — Python {sys.version.split()[0]}, Sphinx {sphinx.__version__}", "",
            f"Baseline (no additions): {cell({'build': results['baseline']})}", "",
            "| Extension | Version | Result |", "|---|---|---|"]
for e, v in results["builtin"].items():
    md_lines.append(f"| `{e}` | built-in | {cell(v)} |")
for d, v in results["third"].items():
    md_lines.append(f"| `{d}` ({v.get('module', '?')}) | {v.get('version', '?')} | {cell(v)} |")
ml = results["myst_linkify"]
md_lines.append(f"| myst `linkify` (linkify-it-py) | {results['libs'].get('linkify-it-py')} | "
                f"{cell({'build': ml}) if isinstance(ml, dict) else ml} |")
md_lines += ["", f"Combined, all that passed alone ({len(passing)}): {cell({'build': results['combined_passing']})}",
             f"Combined, all loadable ({len(loadable)}): {cell({'build': results['combined_all']})}", ""]
summary = os.environ.get("GITHUB_STEP_SUMMARY")
text = "\n".join(md_lines) + "\n"
print(text)
if summary:
    with open(summary, "a") as f:
        f.write(text)
