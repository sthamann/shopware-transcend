"""An offline, script-free view of whole-extension coverage. Do not copy source code into the page."""

from html import escape


def render(results, issues, bundle=None):
    parts = [
        """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>Transcend · Conversion review</title>
<style>
*{box-sizing:border-box}body{margin:0 auto;padding:5vw;max-width:1220px;color:#192838;background:#f6f7fa;font:16px/1.5 system-ui}
header{padding-bottom:18px;border-top:4px solid #1661ea}h1{font-size:clamp(28px,4vw,48px);line-height:1.1;letter-spacing:-.04em;margin:28px 0 12px}
h2{font-size:19px;margin:32px 0 12px}small,em{font-size:13px;font-style:normal;color:#526373}span{font-variant-numeric:tabular-nums}
b{font-size:32px;display:block;font-weight:600;letter-spacing:-.035em}section{display:grid;grid-template-columns:repeat(auto-fit,minmax(145px,1fr));gap:1px;background:#dce1e8;border:1px solid #dce1e8}
section div{background:white;padding:16px}article{border:1px solid #dce1e8;border-radius:9px;overflow:hidden}
details{background:#fff;border-bottom:1px solid #dce1e8;padding:16px 21px}details:last-child{border:0}
summary{display:grid;grid-template-columns:2fr 1fr repeat(4,.6fr);gap:10px;cursor:pointer;align-items:center}
summary:hover strong,a{color:#1454bf}strong,li{overflow-wrap:anywhere}strong:before{content:'＋ ';color:#1661ea}details[open] strong:before{content:'− '}
details small{display:block}details p{margin:14px 0 0}a{margin-right:18px}i{font-style:normal;color:#8f4703;font-weight:600}
li{margin:5px 0}footer{margin-top:24px;color:#526373;font-size:14px}
@media(max-width:760px){summary{grid-template-columns:repeat(4,1fr)}strong,summary em{grid-column:span 4}details{padding:14px}}
</style><header><p>TRANSCEND &nbsp; / &nbsp; UCIR</p><h1>Extension conversion</h1>
Select an extension to inspect its surfaces, available targets and unresolved behavior. <a href="profile.json">Open the application profile</a></header>"""
    ]
    stats = [
        ("Extensions", len(results)),
        ("Source files", sum(x["files"] for x in results)),
        ("Capabilities", sum(x["capabilities"] for x in results)),
        ("Procedures", sum(sum(x["procedures"].values()) for x in results)),
        ("Value programs", sum(len(x.get("virtualized", {}).get("entries", [])) for x in results)),
        ("Hybrid methods", sum(len(x.get("virtualized", {}).get("hybrid", [])) for x in results)),
    ]
    parts.append("<section>" + "".join(f"<div><b>{v}</b>{k}</div>" for k, v in stats) + "</section>")
    if bundle:
        links = '<a href="bundle/shopware.zip">Shopware</a><a href="bundle/bundle.json">Settings and pins</a>'
        if any("virtualized" in v for v in bundle["members"].values()):
            links += '<a href="bundle/virtualized.zip">Rust variant</a>'
        parts.append(f"<h2>Shared Shopware plugin · {escape(bundle['installRoot'])}</h2><p>{links}</p>")
        parts.append(
            "<p>"
            + " · ".join(escape(k + " (" + v["configPrefix"] + ")") for k, v in bundle["members"].items())
            + "</p>"
        )
    if issues:
        parts.append("<h2>Failed inputs</h2>")
        for issue in issues:
            parts.append(
                "<p>" + escape(issue["source"]) + " · " + escape(issue.get("error", "build failure")) + "</p>"
            )
    parts.append(
        """<h2>Execution by extension</h2><p>Local procedures have a translated body. Linked procedures also need external calls. Host procedures retain their original implementation. Value programs can return directly from Rust. In hybrid methods Rust controls branches and execution order while PHP retains service calls and objects. Counts describe generated code, not observed traffic.</p><article>"""
    )
    for row in results:
        ident = escape(row["id"])
        target = row["target"]
        base = "extensions/" + ident + "/"
        m = row["procedures"]
        counts = [
            ("Files", row["files"]),
            ("Local", m.get("local", 0)),
            ("Linked", m.get("linked", 0)),
            ("Host", m.get("host", 0)),
        ]
        numbers = "".join(f"<span>{v}<small>{k}</small></span>" for k, v in counts)
        errors = row.get("schemas", {}).get("errors", []) + row.get("hosted", {}).get("schemas", {}).get(
            "errors", []
        )
        status = (
            "Schema error"
            if errors
            else ("Unresolved" if target == "unresolved" else f"{len(row['gaps'])} review notes")
        )
        parts.append(
            f"<details><summary><strong>{ident}<small>{escape(row['platform'])}</small></strong><em>{target}<small><i>{status}</i></small></em>{numbers}</summary>"
        )
        parts.append("<p>" + " · ".join(f"{escape(k)} ({v})" for k, v in sorted(row["areas"].items())) + "</p>")
        parts.append(
            f"<p>{row['bindings']} platform bindings · {len(row.get('virtualized', {}).get('entries', []))} value programs · "
            f"{len(row.get('virtualized', {}).get('calls', []))} service bindings · "
            f"{len(row.get('virtualized', {}).get('hybrid', []))} hybrid methods · "
            f"{len(row.get('virtualized', {}).get('expressions', []))} embedded expressions</p>"
        )
        parts.append(
            "<p>Procedures by language · "
            + " · ".join(f"{escape(k)} ({v})" for k, v in row.get("languages", {}).items())
            + "</p>"
        )
        if row.get("interface"):
            ui = row["interface"]
            parts.append(
                f"<p>Interface · {ui['screens']} registrations · {ui['fields']} settings · {ui['templates']} templates · {ui['events']} executable events · {ui['resources']} resources</p>"
            )
        notes = []
        for g in row["gaps"]:
            notes.append(
                str(
                    g.get("why")
                    or g.get("message")
                    or g.get("reason")
                    or g.get("code")
                    or g.get("kind")
                    or "See report"
                )
                if isinstance(g, dict)
                else str(g)
            )
        notes.extend("Invalid schema · " + x for x in errors)
        if notes:
            parts.append(
                "<ul>" + "".join("<li>" + escape(note) + "</li>" for note in dict.fromkeys(notes)) + "</ul>"
            )
        links = {"Module": "module.json", "Report": "report.json", "UCIR": "extension.ucir"}
        if target in ("plugin", "app", "bridge"):
            links["Shopware"] = "shopware.zip"
        if row.get("virtualized"):
            links["Rust variant"] = "virtualized.zip"
        if row.get("hosted"):
            links.update({"Hosted app": "hosted/app.zip", "Worker": "hosted/host.zip"})
            if row["hosted"].get("virtualized"):
                links["Rust worker"] = "hosted/virtualized-host.zip"
        if "inferred" in row:
            links["Inference checks"] = "inference.json"
            if row["inferred"]:
                links["Inferred functions"] = "inferred.module.json"
        if "features" in row:
            links["Feature proposals"] = "features.json"
        parts.append("<p>" + "".join(f'<a href="{base}{v}">{k}</a>' for k, v in links.items()) + "</p></details>")
    parts.append(
        "</article><footer>Private build output. Targets are alternatives. Check each integration in staging before deploying. Translation counts do not measure behavioral equivalence.</footer></html>"
    )
    return "".join(parts).encode()
