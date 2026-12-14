"""Compare each downstream project's 'current' and 'proposed' builds (test-only harness)."""
import json
import pathlib
import sys

rows = {}
for f in pathlib.Path(sys.argv[1]).rglob("*.json"):
    r = json.loads(f.read_text())
    if "leg" in r:
        rows.setdefault(r["repo"], {})[r["leg"]] = r


def html_ok(r):
    return r is not None and r["install_rc"] == 0 and r["html_rc"] == 0


def pdf_ok(r):
    p = r and r.get("pdf")
    if not p:
        return None
    return p["latex_rc"] == 0 and bool(p["latexmk"]) and all(x["pdf_exists"] for x in p["latexmk"])


def pages(r):
    p = r and r.get("pdf")
    return [x["pages"] for x in p["latexmk"]] if p else None


summary, lines = [], []
for repo in sorted(rows):
    c, p = rows[repo].get("current"), rows[repo].get("proposed")
    hc, hp = html_ok(c), html_ok(p)
    pc, pp = pdf_ok(c), pdf_ok(p)

    def verdict(a, b):
        if a is None and b is None:
            return "n/a"
        return {(True, True): "both pass", (False, False): "both fail", (True, False): "REGRESSION",
                (False, True): "fixed"}.get((a, b), "missing")

    new_w = sorted(set(p["warnings"]) - set(c["warnings"])) if c and p else []
    gone_w = sorted(set(c["warnings"]) - set(p["warnings"])) if c and p else []
    pkg_diff = sorted(k for k in set(c["packages"]) | set(p["packages"])
                      if c["packages"].get(k) != p["packages"].get(k)) if c and p else []
    s = {"repo": repo, "html": verdict(hc, hp), "pdf": verdict(pc, pp),
         "html_files": [c and c["html_files"], p and p["html_files"]], "pages": [pages(c), pages(p)],
         "sphinx": [c and c["sphinx"], p and p["sphinx"]], "new_warnings": new_w, "gone_warnings": gone_w,
         "packages_differing": pkg_diff, "W": (c or p or {}).get("W")}
    summary.append(s)
    lines.append(f"| {repo} | {s['html']} | {s['pdf']} | {s['html_files'][0]} / {s['html_files'][1]} | "
                 f"{s['pages'][0]} / {s['pages'][1]} | {s['sphinx'][0]} / {s['sphinx'][1]} | {len(new_w)} | {len(gone_w)} |")

count = lambda k, v: sum(1 for s in summary if s[k] == v)
head = [f"Projects: {len(summary)}",
        f"HTML: both pass {count('html', 'both pass')}, both fail {count('html', 'both fail')}, "
        f"REGRESSION {count('html', 'REGRESSION')}, fixed {count('html', 'fixed')}, missing {count('html', 'missing')}",
        f"PDF: both pass {count('pdf', 'both pass')}, both fail {count('pdf', 'both fail')}, "
        f"REGRESSION {count('pdf', 'REGRESSION')}, fixed {count('pdf', 'fixed')}, n/a {count('pdf', 'n/a')}, missing {count('pdf', 'missing')}",
        "",
        "| Project | HTML | PDF | HTML files (cur / prop) | PDF pages (cur / prop) | Sphinx (cur / prop) | New warnings | Gone warnings |",
        "|---|---|---|---|---|---|---|---|"]
md = "\n".join(head + lines) + "\n"
pathlib.Path("summary.md").write_text(md)
pathlib.Path("summary.json").write_text(json.dumps(summary, indent=1))
print(md)
