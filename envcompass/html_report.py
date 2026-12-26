"""Self-contained, offline HTML presentation of a completed local check."""
from __future__ import annotations

from html import escape


STYLE = r"""*{box-sizing:border-box} :root{color-scheme:dark;--bg: #0a1119;--panel: #0f1923;--line: #344d59;--muted: #bbcbd1;--text: #edf4f5;--blue: #a4d6e0;--red:#ff8b93;--amber: #e8bc83;--green:#73dcb0}
html{min-width:0} body{margin:0;background:var(--bg);color:var(--text);font-family:Inter,system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;line-height:1.55;font-size:15px} header{border-bottom:1px solid var(--line);background:#0d1420}.shell{max-width:1180px;width:calc(100% - 64px);margin:0 auto}.top{min-height:64px;display:flex;align-items:center;justify-content:space-between;gap:12px}.brand{display:flex;gap:12px;align-items:center;font-size:14px;font-weight:650;letter-spacing:-.02em}.mark{width:26px;height:26px;display:grid;place-items:center;border:1px solid #416998;background:#152940;color:var(--blue);font:700 13px ui-monospace,monospace}.subbrand{color:var(--muted);font:600 10px ui-monospace,SFMono-Regular,Consolas,monospace;letter-spacing:.13em;text-transform:uppercase}.local{color:var(--muted);font-size:12px;display:flex;align-items:center;gap:7px}.local:before{content:"";background:var(--green);width:7px;height:7px;border-radius:50%} main{padding:42px 0 42px}.hero{display:flex;align-items:flex-end;justify-content:space-between;gap:22px;margin-bottom:26px}.eyebrow{color:var(--blue);font:600 11px ui-monospace,SFMono-Regular,Consolas,monospace;letter-spacing:.13em;text-transform:uppercase;margin:0 0 10px}h1{font-size:clamp(28px,4vw,42px);letter-spacing:-.045em;line-height:1.15;margin:0 0 9px;font-weight:650}p{margin:0} .intro{color:var(--muted);max-width:700px}.status{border:1px solid currentColor;display:inline-flex;align-items:center;gap:8px;white-space:nowrap;letter-spacing:.1em;text-transform:uppercase;font:700 12px ui-monospace,SFMono-Regular,Consolas,monospace;padding:9px 13px;background:#101b2c}.status:before{content:"";width:8px;height:8px;border-radius:50%;background:currentColor} .tone-fail{color:var(--red)} .tone-warn{color:var(--amber)} .tone-pass{color:var(--green)} .tone-info{color:var(--blue)} .metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(150px,100%),1fr));gap:10px;margin-bottom:30px}.metric{border:1px solid var(--line);background:var(--panel);padding:17px 18px;min-width:0}.metric small{display:block;color:var(--muted);font-size:11px;text-transform:uppercase;letter-spacing:.08em;font-weight:600}.metric strong{display:block;font:600 clamp(23px,3vw,34px)/1.2 ui-monospace,SFMono-Regular,Consolas,monospace;letter-spacing:-.05em;margin-top:8px;overflow-wrap:anywhere}.heading{display:flex;justify-content:space-between;align-items:baseline;gap:12px;margin:0 0 10px} h2{margin:0;font-size:17px;letter-spacing:-.02em;font-weight:650}.subtext{font-size:12px;color:var(--muted)} .panel{border:1px solid var(--line);background:var(--panel);min-width:0}.row{display:grid;grid-template-columns:104px minmax(0,1.35fr) minmax(0,1fr);gap:14px;padding:15px 18px;align-items:start;border-top:1px solid var(--line);min-width:0}.row:first-child{border-top:none}.rowhead{background:#151f2f;font-size:10px;text-transform:uppercase;letter-spacing:.1em;color:var(--muted);font-weight:600}.badge{display:inline-block;font:700 11px ui-monospace,SFMono-Regular,Consolas,monospace;letter-spacing:.04em;border:1px solid currentColor;padding:5px 8px;white-space:nowrap}.code{font:600 12px ui-monospace,SFMono-Regular,Consolas,monospace;overflow-wrap:anywhere;display:block;margin:0 0 4px;color:#c5ddff}.detail{font-size:13px;color:var(--muted);overflow-wrap:anywhere}.path{font:12px/1.6 ui-monospace,SFMono-Regular,Consolas,monospace;color:#d4e4f9;overflow-wrap:anywhere;display:block;margin:2px 0}.empty{padding:26px 18px;display:flex;align-items:center;gap:12px}.empty strong{display:block;font-size:15px}.empty p{color:var(--muted);font-size:13px}.section{margin-bottom:26px}.twocol{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:14px}.list{padding:13px 18px;list-style:none;margin:0}.list li{padding:6px 0;border-bottom:1px solid #223044}.list li:last-child{border:none}.notice{border-left:2px solid var(--blue);padding:12px 15px;background:#141e2e;color:#b1c2d7;font-size:13px;overflow-wrap:anywhere}.notice strong{color:var(--text)}footer{color:var(--muted);padding:18px 0;border-top:1px solid var(--line);font-size:11px;display:flex;justify-content:space-between;flex-wrap:wrap;gap:10px}code{font-family:ui-monospace,SFMono-Regular,Consolas,monospace}
@media(max-width:780px){.shell{width:calc(100% - 36px)}main{padding-top:27px}.hero{align-items:flex-start;flex-direction:column;gap:12px}.metrics{grid-template-columns:repeat(2,minmax(0,1fr));margin-bottom:22px}.metric{padding:12px 14px}.twocol{grid-template-columns:1fr}.row{grid-template-columns:1fr;gap:7px;padding:14px}.rowhead{display:none}.top{min-height:54px}.brand{gap:7px}.subbrand{display:none}.local{font-size:11px}.heading{align-items:flex-start}.path{font-size:11px}}
@media print{body{background:white;color:black}.panel,.metric,.notice,header,.rowhead{background:white;color:black}.detail,.intro,.subtext,.local,.path,.code,.notice,.notice strong,.metric small{color:#222}.status{background:white} .shell{width:95%}.row{break-inside:avoid}.metric{break-inside:avoid}}

/* ONCILLA / Night Lab */
@media screen {
  html { isolation: isolate; background: #0a1119; }
  body { background: transparent; }
  header.top, header:not(.hero), .top {
    background: rgba(9, 17, 26, .91);
    border-color: #344d59;
  }
  h1 { color: #edf4f5; font-weight: 780; letter-spacing: -.045em; }
  .eyebrow, .kicker { color: #a4d6e0; }
  :focus-visible { outline: 2px solid #d5faff; outline-offset: 3px; }
}

@media screen {
  html { background: linear-gradient(135deg, #0a1119 30%, #112530) fixed; }
}
"""


def text(value: object) -> str:
    # Escape HTML and expose non-printing characters without rendering them.
    clean = "".join(c if c.isprintable() else ascii(c)[1:-1] for c in str(value))
    return escape(clean, quote=True)


def metric(label: str, value: object, tone: str = "") -> str:
    return f'<div class="metric"><small>{text(label)}</small><strong class="{tone}">{text(value)}</strong></div>'


def frame(name: str, monogram: str, content: str, footer: str) -> str:
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta http-equiv="Content-Security-Policy" content="default-src &#39;none&#39;; style-src &#39;unsafe-inline&#39;; base-uri &#39;none&#39;; form-action &#39;none&#39;">'
        f'<title>{text(name)} · Report</title><style>{STYLE}</style></head><body>'
        '<header><div class="shell top"><div class="brand">'
        f'<span class="mark" aria-hidden="true">{text(monogram)}</span>{text(name)}'
        '<span class="subbrand">/ Oncilla tools</span></div><div class="local">Local report</div></div></header>'
        f'<main class="shell">{content}</main><footer class="shell"><span>{text(footer)}</span>'
        '<span>Offline · No external assets</span></footer></body></html>\n'
    ).encode("ascii", "xmlcharrefreplace").decode("ascii")


_TONES = {"error": "tone-fail", "warning": "tone-warn", "info": "tone-info"}


def _files(files: list[str], title: str, subtitle: str) -> str:
    items = ''.join(f'<li><span class="path">{text(path)}</span></li>' for path in files)
    if not items:
        items = '<li class="detail">No matching files</li>'
    return (f'<section class="panel"><div style="padding:14px 18px 0"><h2>{title}</h2>'
            f'<p class="subtext">{subtitle}</p></div><ul class="list">{items}</ul></section>')


def html_text(report, exit_code: int) -> str:
    """Render only findings, source paths and read/metadata file accounting."""
    counts = report.counts()
    status = "Errors found" if counts['error'] else "Warnings found" if counts['warning'] else "Notes found" if counts['info'] else "No differences found"
    tone = "tone-fail" if counts['error'] else "tone-warn" if counts['warning'] else "tone-info" if counts['info'] else "tone-pass"
    cards = [metric("Errors", counts["error"], "tone-fail"), metric("Warnings", counts["warning"], "tone-warn"),
             metric("Notes", counts["info"], "tone-info"), metric("Files read", len(report.read_files)),
             metric("Metadata only", len(report.metadata_files)), metric("Exit status", exit_code, tone)]
    content = ('<section class="hero"><div><p class="eyebrow">Report / project configuration</p>'
               '<h1>Environment diagnosis</h1><p class="intro">Compare declared runtime channels, package managers and project configuration. Never executes project code.</p></div>'
               f'<span class="status {tone}">{status}</span></section>'
               f'<section class="metrics" aria-label="Summary">{"".join(cards)}</section>')
    rows = []
    for item in report.findings:
        sources = ''.join(f'<span class="path">{text(source)}</span>' for source in item.sources) or '<span class="path">—</span>'
        rows.append(f'<div class="row"><div><span class="badge {_TONES[item.level]}">{text(item.level.upper())}</span></div>'
                    f'<div><span class="code">{text(item.code)}</span><p class="detail">{text(item.message)}</p></div><div>{sources}</div></div>')
    if rows:
        body = '<div class="row rowhead"><span>Level</span><span>Rule / finding</span><span>Evidence sources</span></div>' + ''.join(rows)
    else:
        body = ('<div class="empty"><span class="status tone-pass">Clear</span><div>'
                '<strong>No findings</strong><p>No differences were found within the supported checks.</p></div></div>')
    content += (f'<section class="section"><div class="heading"><h2>Findings</h2>'
                f'<span class="subtext">{len(report.findings)} reported</span></div><div class="panel">{body}</div></section>')
    content += ('<section class="section"><div class="heading"><h2>Inspection coverage</h2></div><div class="twocol">'
                + _files(report.read_files, "Text declarations", "Supported configuration text read")
                + _files(report.metadata_files, "Metadata-only entries", "Contents not opened") + '</div></section>')
    content += ('<aside class="notice"><strong>Scope:</strong> Read-only static configuration check. No network, installations, project execution or .env file contents. Unsupported syntax may reduce coverage; this is not a vulnerability scanner.</aside>')
    return frame("EnvCompass", "EC", content, f"Schema 1 · exit {exit_code}")
