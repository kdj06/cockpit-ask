"""Builds backend/static/cockpit.html from the prototype cockpit.

The dashboards keep their built-in sample data. The Ask page and the Report panel are replaced
with code that talks to the cockpit backend (ask_and_reports.js), and a sign-in screen is added.

Usage: python build_page.py <prototype.html> <output.html>
"""

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

CSS = """
/* ask page: real answers */
.viz{margin-top:8px}
.atext{margin-top:3px;white-space:pre-wrap}
.akpi{padding:6px 2px 2px}
.akpi .v{font-size:30px;font-weight:700;letter-spacing:-.01em}
.akpi .l{font-size:12px;color:var(--ink2);margin-top:2px}
.akpi .d{font-size:12px;color:var(--ink2);margin-top:6px}
.akpi .d .up,.akpi .d .dn{font-weight:650;color:var(--ink);margin-right:4px}
.atab{max-height:300px;overflow:auto;margin-top:2px;border:1px solid var(--line);border-radius:8px;background:#fff}
.atab table.t{table-layout:auto}
.atab table.t th.n{text-align:right}
.atab table.t th{position:sticky;top:0;background:#fff;cursor:default}
.atab table.t td{height:24px;max-width:260px}
.prov{font-size:11px;color:var(--ink3);margin-top:6px}
.gov .warn{border-color:#f3c98b;color:#8a4b00;background:#fff8ec}
.m.err{border-color:#f5c2c0;background:#fff7f6}
.dnut{display:flex;gap:16px;align-items:center}
.dnut svg{flex:none}
.dnl{flex:1;min-width:0;display:flex;flex-direction:column;gap:5px;font-size:12px}
.dnl div{display:grid;grid-template-columns:10px 1fr auto 50px;gap:7px;align-items:center}
.dnl i{width:10px;height:10px;border-radius:2px}
.dnl span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.dnl b{font-weight:600;font-variant-numeric:tabular-nums}
.dnl em{font-style:normal;color:var(--ink3);text-align:right;font-variant-numeric:tabular-nums}
.suggs{max-height:66px;overflow-y:auto;scrollbar-width:thin}
.suggs.off{opacity:.45;pointer-events:none}
.btn:disabled,.btn[disabled]{opacity:.5;cursor:default;pointer-events:none}
.lnk[disabled]{opacity:.3;pointer-events:none}
.composer input:disabled{background:#f7f9fc}
.sheet section .ra{min-height:30px}
.who{font-size:12px;color:#9fb4d3;white-space:nowrap}
#login{position:fixed;inset:0;z-index:95;background:rgba(15,33,71,.72);display:none;align-items:center;justify-content:center}
#login.on{display:flex}
#login form{background:#fff;border-radius:14px;padding:26px 28px;width:340px;display:flex;flex-direction:column;gap:10px;box-shadow:0 20px 60px rgba(0,0,0,.3)}
#login h2{margin:0;font-size:18px}
#login p{margin:0 0 6px;color:var(--ink2);font-size:12.5px}
#login label{font-size:12px;color:var(--ink2);display:flex;flex-direction:column;gap:4px}
#login input{border:1px solid var(--line);border-radius:8px;padding:9px 11px;font:inherit;font-size:13px}
#login input:focus{outline:2px solid #bfe3f6;border-color:var(--brand)}
#login .btn{text-align:center;padding:8px 10px;margin-top:4px}
#loginErr{color:var(--crit-t);font-size:12px;min-height:16px}
#toast{position:fixed;left:50%;bottom:22px;transform:translateX(-50%);background:var(--navy);color:#fff;padding:9px 14px;border-radius:9px;font-size:12.5px;z-index:96;display:none;max-width:560px}
#toast.on{display:block}
"""

OVERLAYS = """
<div id="login" role="dialog" aria-modal="true" aria-label="Sign in"><form id="loginForm">
  <h2>Sign in</h2><p>Tawuniya Mobility executive cockpit</p>
  <label>Username<input id="lu" autocomplete="username" required></label>
  <label>Password<input id="lp" type="password" autocomplete="current-password" required></label>
  <div id="loginErr" role="alert"></div>
  <button class="btn p" type="submit">Sign in</button>
</form></div>
<div id="toast" role="status" aria-live="polite"></div>
"""


def replace_once(text: str, old: str, new: str) -> str:
    count = text.count(old)
    if count != 1:
        raise SystemExit(f"Expected exactly one match, found {count}: {old[:70]!r}")
    return text.replace(old, new)


def build(prototype: str) -> str:
    page = prototype
    page = replace_once(page, "</style>", CSS + "</style>")
    page = replace_once(page, "</head>", '<link rel="icon" href="data:,">\n</head>')

    page = replace_once(page, '<button class="pill ai" id="askBtn">Ask your data</button>',
                        '<button class="pill ai" id="askBtn">Ask your data</button>'
                        '<span class="who" id="who"></span><button class="pill" id="signOut" style="display:none">Sign out</button>')
    page = replace_once(page, '<h3 style="margin-top:6px">Ask your data</h3></div></div>',
                        '<h3 style="margin-top:6px">Ask your data</h3></div>'
                        '<button class="btn" id="newConv" title="Forget the previous questions and start fresh">New conversation</button></div>')
    page = replace_once(page, 'placeholder="Ask about claims, payments, repair centres, renewals, makes or cities"',
                        'placeholder="Ask about claims, payments, repair centres, renewals, makes or cities" maxlength="1000"')
    page = replace_once(page, '<div class="tt" id="tt"></div>', '<div class="tt" id="tt"></div>' + OVERLAYS)

    start = page.index("/* ---------- reports: a draft of pinned items")
    end_marker = "$('#composer').onsubmit=e=>{ e.preventDefault(); ask($('#q').value); $('#q').value=''; };\n"
    end = page.index(end_marker) + len(end_marker)
    page = page[:start] + (HERE / "ask_and_reports.js").read_text(encoding="utf-8") + page[end:]

    page = replace_once(page, "go('overview');\ntry{ if(!localStorage", "go('overview'); boot();\ntry{ if(!localStorage")
    return page


def main():
    if len(sys.argv) != 3:
        sys.exit("Usage: python build_page.py <prototype.html> <output.html>")
    src, out = Path(sys.argv[1]), Path(sys.argv[2])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(build(src.read_text(encoding="utf-8")), encoding="utf-8")
    print(f"Wrote {out} ({out.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
