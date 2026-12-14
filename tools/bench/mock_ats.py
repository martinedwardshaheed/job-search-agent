"""A local mock applicant-tracking site for benchmarks. Nothing here reaches an employer.

  python tools/bench/mock_ats.py --port 8765 --log out/mock-log.jsonl

Serves on 127.0.0.1 only:
  /jobs/pmo-analyst      a posting with a site menu, long job text and footer
  /apply/step1           details + CV upload. The FIRST submit always fails the way
                         real sites do: "your CV upload did not complete", shown in a
                         banner ABOVE the form (outside it), with the file cleared.
                         A check that only reads the form misses it. Missing fields
                         are reported the same way.
  /apply/step2           screening questions
  /apply/review          every answer and the file name, and a Submit button
  /apply/confirmation    "Application received", reference MOCK-0001

Every page view, validation error, answer, upload (name + sha256) and the final
submission is appended to the log, so two runs can be compared on what they
actually saw and sent. One applicant at a time (state is per server process).
"""
import argparse
import hashlib
import html
import json
import time
from email.parser import BytesParser
from email.policy import default as email_policy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

QUESTIONS = {
    "q_notice": "What is your notice period?",
    "q_visa": "Do you require visa sponsorship to work in the UAE?",
    "q_why": "Why are you interested in this role? (max 500 characters)",
}
FIELDS = {"full_name": "Full name", "email": "Email", "phone": "Phone"}
NAV = "".join(f'<li><a href="/n/{i}">Menu item {i}</a></li>' for i in range(40))
FOOTER = "".join(f'<a href="/f/{i}">Footer link {i}</a> ' for i in range(60))
JD = "".join(f"<p>Responsibility {i}: coordinate RAID logs, milestone tracking and governance packs "
             f"for stakeholder group {i}.</p>" for i in range(60))

STATE = {"answers": {}, "file": None, "submitted": 0, "step1_posts": 0}
UPLOAD_LOST = "Your CV upload did not complete. Please attach your CV again."
LOG = None


def log(event, **data):
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps({"t": round(time.time(), 3), "event": event, **data}) + "\n")


def page(title, body, banner=""):
    banner_html = f'<div role="alert" class="banner">{html.escape(banner)}</div>' if banner else ""
    return (f"<!doctype html><html><head><title>{html.escape(title)}</title></head><body>"
            f'<nav><ul>{NAV}</ul></nav>{banner_html}<main><h1>{html.escape(title)}</h1>{body}</main>'
            f"<footer>{FOOTER}</footer></body></html>")


def step1(error=""):
    rows = "".join(f'<label for="{k}">{v}</label><input id="{k}" name="{k}" value="'
                   f'{html.escape(STATE["answers"].get(k, ""))}"><br>' for k, v in FIELDS.items())
    body = ('<form method="post" action="/apply/step1" enctype="multipart/form-data">'
            f'{rows}<label for="cv">CV (PDF)</label><input type="file" id="cv" name="cv" accept=".pdf"><br>'
            '<button type="submit">Next</button></form>')
    return page("Apply: PMO Analyst (step 1 of 2)", body, error)


def step2():
    rows = "".join(f'<label for="{k}">{q}</label><textarea id="{k}" name="{k}"></textarea><br>'
                   for k, q in QUESTIONS.items())
    body = f'<form method="post" action="/apply/step2">{rows}<button type="submit">Review</button></form>'
    return page("Apply: PMO Analyst (step 2 of 2)", body)


def review():
    items = "".join(f"<li>{html.escape(FIELDS.get(k) or QUESTIONS.get(k, k))}: {html.escape(v)}</li>"
                    for k, v in STATE["answers"].items())
    f = STATE["file"] or {}
    body = (f"<ul>{items}</ul><p>CV: {html.escape(f.get('name', 'none'))}</p>"
            '<form method="post" action="/apply/submit"><button type="submit">Submit application</button></form>')
    return page("Review your application", body)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, body, code=200):
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def redirect(self, to):
        self.send_response(303)
        self.send_header("Location", to)
        self.end_headers()

    def do_GET(self):
        path = self.path.split("?")[0]
        log("view", path=path)
        if path == "/jobs/pmo-analyst":
            self.send(page("PMO Analyst, Fabrikam (mock)", JD + '<a href="/apply/step1">Apply now</a>'))
        elif path == "/apply/step1":
            self.send(step1())
        elif path == "/apply/step2":
            self.send(step2())
        elif path == "/apply/review":
            self.send(review())
        elif path == "/apply/confirmation":
            self.send(page("Application received", "<p>Thank you. Your reference is MOCK-0001.</p>"))
        else:
            self.send(page("Not found", "<p>No such page.</p>"), 404)

    def body(self):
        return self.rfile.read(int(self.headers.get("Content-Length") or 0))

    def do_POST(self):
        path = self.path.split("?")[0]
        if path == "/apply/step1":
            raw = self.body()
            msg = BytesParser(policy=email_policy).parsebytes(
                b"Content-Type: " + self.headers["Content-Type"].encode() + b"\r\n\r\n" + raw)
            for part in msg.iter_parts():
                name = part.get_param("name", header="content-disposition")
                if part.get_filename():
                    data = part.get_payload(decode=True) or b""
                    if data:
                        STATE["file"] = {"name": part.get_filename(), "sha256": hashlib.sha256(data).hexdigest()}
                        log("upload", **STATE["file"])
                elif name:
                    STATE["answers"][name] = part.get_content().strip()
            STATE["step1_posts"] += 1
            if STATE["step1_posts"] == 1:            # the deterministic error outside the form
                STATE["file"] = None
                log("validation_error", message=UPLOAD_LOST)
                self.send(step1(UPLOAD_LOST))
                return
            missing = [FIELDS[k] for k in FIELDS if not STATE["answers"].get(k)]
            if not STATE["file"]:
                missing.append("CV")
            if missing:
                err = "There was a problem with your application: " + ", ".join(missing) + " is required."
                log("validation_error", message=err)
                self.send(step1(err))
                return
            log("answers", step=1, answers={k: STATE["answers"][k] for k in FIELDS})
            self.redirect("/apply/step2")
        elif path == "/apply/step2":
            form = {k: v[0] for k, v in parse_qs(self.body().decode("utf-8")).items()}
            STATE["answers"].update({k: form.get(k, "") for k in QUESTIONS})
            log("answers", step=2, questions=QUESTIONS, answers={k: form.get(k, "") for k in QUESTIONS})
            self.redirect("/apply/review")
        elif path == "/apply/submit":
            STATE["submitted"] += 1
            log("submitted", count=STATE["submitted"], answers=STATE["answers"], file=STATE["file"])
            self.redirect("/apply/confirmation")
        else:
            self.send(page("Not found", ""), 404)


def main():
    global LOG
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--log", required=True)
    a = ap.parse_args()
    LOG = a.log
    ThreadingHTTPServer(("127.0.0.1", a.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
