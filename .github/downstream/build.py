"""Build one downstream project's docs the way Read the Docs does, and record the result.

Test-only harness for canonical/sphinx-stack#667. Reads the project's entry from
ENTRY (JSON) and the leg name from LEG. Expects the project checked out in ./target.
Writes results/<leg>__<repo>.json plus logs. Never fails the job on build errors:
the comparison between legs happens in summarize.py.
"""
import json
import os
import pathlib
import re
import subprocess
import sys
import time

entry = json.loads(os.environ["ENTRY"])
leg = os.environ["LEG"]
key = f"{leg}__{entry['repo'].replace('/', '__')}"
root = pathlib.Path.cwd()
target = (root / "target").resolve()
results = root / "results"
logs = results / "logs" / key
logs.mkdir(parents=True, exist_ok=True)
venv = pathlib.Path(os.environ["RUNNER_TEMP"]) / "rtd-venv"
out = target / "_readthedocs"
slug = entry["name"].lower().replace("_", "-")

env = dict(os.environ)
env.update({
    "READTHEDOCS": "True",
    "READTHEDOCS_PROJECT": slug,
    "READTHEDOCS_LANGUAGE": "en",
    "READTHEDOCS_VERSION": "latest",
    "READTHEDOCS_VERSION_NAME": "latest",
    "READTHEDOCS_VERSION_TYPE": "branch",
    "READTHEDOCS_CANONICAL_URL": f"https://{slug}.readthedocs-hosted.com/en/latest/",
    "READTHEDOCS_OUTPUT": str(out) + "/",
    "READTHEDOCS_VIRTUALENV_PATH": str(venv),
    "READTHEDOCS_REPOSITORY_PATH": str(target),
    "READTHEDOCS_GIT_IDENTIFIER": "main",
    "PATH": f"{venv / 'bin'}:{os.environ['PATH']}",
    "PIP_DISABLE_PIP_VERSION_CHECK": "1",
})
steps = []


def run(name, cmd, cwd, timeout=1800):
    t0 = time.time()
    try:
        p = subprocess.run(cmd, cwd=cwd, env=env, shell=isinstance(cmd, str), timeout=timeout,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
        rc, text = p.returncode, p.stdout
    except subprocess.TimeoutExpired as e:
        rc, text = -999, (e.stdout or "") if isinstance(e.stdout, str) else ""
    (logs / f"{len(steps):02d}-{re.sub(r'[^a-z0-9]+', '-', name.lower())}.log").write_text(text)
    steps.append({"step": name, "rc": rc, "seconds": round(time.time() - t0)})
    print(f"::group::{name} (rc={rc})\n{text[-20000:]}\n::endgroup::", flush=True)
    return rc, text


py = str(venv / "bin" / "python")
ok = True
run("create venv", [sys.executable, "-m", "venv", str(venv)], target)
run("upgrade pip setuptools", [py, "-m", "pip", "install", "--upgrade", "--no-cache-dir", "pip", "setuptools"], target)
for c in entry.get("pre_install", []):
    run("pre_install: " + c[:60], c, target)
rc, _ = run("install sphinx", [py, "-m", "pip", "install", "--upgrade", "--no-cache-dir", "sphinx"], target)
install_rc = rc
for r in entry.get("requirements", []):
    rc, _ = run("install -r " + r, [py, "-m", "pip", "install", "--exists-action=w", "--no-cache-dir", "-r", r], target)
    install_rc = install_rc or rc
for p in entry.get("pip", []):
    rc, _ = run("install " + p, [py, "-m", "pip", "install", "--upgrade", "--upgrade-strategy", "only-if-needed",
                                 "--no-cache-dir", p], target)
    install_rc = install_rc or rc
for c in entry.get("post_install", []):
    rc, _ = run("post_install: " + c[:60], c, target)
for c in entry.get("pre_build", []):
    rc, _ = run("pre_build: " + c[:60], c, target)

conf_dir = (target / entry["conf"]).parent
builder = "dirhtml" if entry.get("builder") == "dirhtml" else "html"
w = ["-W", "--keep-going"] if entry.get("W") else []
html_rc, html_log = run("sphinx html", [py, "-m", "sphinx", "-T", *w, "-j", "auto", "-b", builder,
                                        "-d", "_build/doctrees", "-D", "language=en", ".", str(out / "html")], conf_dir)
warnings = sorted({re.sub(r"^\S*?/target/", "", l.strip()) for l in html_log.splitlines()
                   if re.search(r"\b(WARNING|ERROR|CRITICAL)\b", l)})
html_files = len(list((out / "html").rglob("*.html"))) if (out / "html").exists() else 0

pdf = None
if entry.get("pdf"):
    latex_rc, latex_log = run("sphinx latex", [py, "-m", "sphinx", "-T", "-b", "latex", "-d", "_build/doctrees",
                                               "-D", "language=en", ".", str(out / "pdf")], conf_dir)
    pdf = {"latex_rc": latex_rc, "latexmk": []}
    texs = sorted((out / "pdf").glob("*.tex")) if (out / "pdf").exists() else []
    for tex in texs:
        job = slug if len(texs) == 1 else tex.stem
        rc, log = run(f"latexmk {tex.name}", ["latexmk", "-r", "latexmkrc", "-pdf", "-f", "-dvi-", "-ps-",
                                               f"-jobname={job}", "-interaction=nonstopmode", tex.name], out / "pdf")
        pages = re.findall(r"Output written on \S+ \((\d+) pages?", log)
        pdf["latexmk"].append({"tex": tex.name, "rc": rc, "pdf_exists": (out / "pdf" / f"{job}.pdf").exists(),
                               "pages": int(pages[-1]) if pages else None,
                               "tex_errors": len(re.findall(r"(?m)^! ", log))})

_, ver = run("python -VV", [py, "-VV"], target)
_, freeze = run("pip freeze", [py, "-m", "pip", "freeze", "--all"], target)
_, check = run("pip check", [py, "-m", "pip", "check"], target)
osr = pathlib.Path("/etc/os-release")
m = re.search(r'PRETTY_NAME="([^"]+)"', osr.read_text()) if osr.exists() else None
result = {
    "repo": entry["repo"], "leg": leg, "python": ver.strip(),
    "os": m.group(1) if m else sys.platform,
    "W": entry.get("W"), "builder": builder, "install_rc": install_rc, "html_rc": html_rc,
    "html_files": html_files, "warnings": warnings, "pdf": pdf, "steps": steps,
    "sphinx": next((l.split("==")[1] for l in freeze.splitlines() if l.lower().startswith("sphinx==")), None),
    "packages": {l.split("==")[0].lower(): l.split("==")[1] for l in freeze.splitlines() if "==" in l},
    "pip_check": check.strip()[-2000:],
}
(results / f"{key}.json").write_text(json.dumps(result, indent=1))
print(json.dumps({k: result[k] for k in ("repo", "leg", "python", "os", "install_rc", "html_rc", "html_files", "pdf")}, indent=1))
