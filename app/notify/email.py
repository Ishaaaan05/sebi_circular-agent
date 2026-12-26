import html
import os
import smtplib
from email.message import EmailMessage

from dotenv import load_dotenv

from app.agent.graph import CUT_MARK

load_dotenv()


def send_email(subject, body, html_body=None):
    user = os.getenv("SMTP_USER")
    pwd = (os.getenv("SMTP_APP_PASSWORD") or "").replace(" ", "")
    to = os.getenv("ALERT_TO", user)
    if not user or not pwd:
        raise RuntimeError("SMTP_USER / SMTP_APP_PASSWORD missing in .env")
    msg = EmailMessage()
    msg["From"] = user
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    if html_body:
        msg.add_alternative(html_body, subtype="html")
    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
        server.login(user, pwd)
        server.send_message(msg)


def _e(x):
    return html.escape(str(x)) if x is not None else ""


def _row(label, value, hl=False):
    bg = "background:#fff7e6;" if hl else ""
    return (
        '<tr><td style="padding:5px 10px 5px 0;color:#64748b;font-size:13px;'
        f'vertical-align:top;white-space:nowrap">{label}</td>'
        f'<td style="padding:5px 0;font-size:14px;{bg}">{value}</td></tr>'
    )


def build_html(states, day):
    cards = []
    for st in states:
        rec = st["record"]
        ex = st.get("extraction")
        head = (
            '<div style="font-size:16px;font-weight:600;line-height:1.35">'
            f'<a href="{_e(rec["page_url"])}" style="color:#1a56db;text-decoration:none">{_e(rec["title"])}</a></div>'
            f'<div style="color:#64748b;font-size:12px;margin-top:2px">SEBI &middot; {_e(rec.get("date"))}</div>'
        )
        if not ex:
            body = '<div style="margin-top:10px;color:#b45309">Summary unavailable. Open the link to read the circular.</div>'
        else:
            eff, ddl = ex.get("effective_date"), ex.get("deadline")
            badge = (
                '<span style="display:inline-block;background:#eff6ff;color:#1a56db;border:1px solid #bfdbfe;'
                f'border-radius:999px;padding:2px 10px;font-size:12px;margin-top:8px">{_e(ex.get("topic"))}</span>'
            )
            rows = "".join([
                _row("What changed", _e(ex.get("summary"))),
                _row("Applies to", _e(ex.get("applies_to") or "not stated in the circular")),
                _row("Effective date", _e(eff) if eff else '<span style="color:#94a3b8">not stated in the circular</span>'),
                _row("Deadline", _e(ddl) if ddl else '<span style="color:#94a3b8">not stated in the circular</span>', hl=bool(ddl)),
            ])
            if ex.get("recurring"):
                duties = "<br>".join(f'{_e(r["duty"])}: <b>{_e(r["when"])}</b>' for r in ex["recurring"])
                rows += _row("Repeating duties", duties, hl=True)
            related = ""
            if st.get("related"):
                items = "".join(
                    f'<li style="margin:3px 0"><a href="{_e(r["url"])}" style="color:#1a56db">{_e(r["title"])}</a> '
                    f'<span style="color:#94a3b8">({_e(r["date"])})</span></li>'
                    for r in st["related"]
                )
                related = (
                    '<div style="margin-top:10px;font-size:13px;color:#475569"><b>Related earlier circulars</b> '
                    '<span style="color:#94a3b8">(suggested, not verified)</span>'
                    f'<ul style="margin:4px 0 0 18px;padding:0">{items}</ul></div>'
                )
            note = ""
            if CUT_MARK in st.get("text", ""):
                note = ('<div style="margin-top:10px;font-size:13px;color:#b45309">Very long circular: its middle part '
                        'was not read. Check the original for dates.</div>')
            body = badge + '<table style="margin-top:8px;border-collapse:collapse;width:100%">' + rows + "</table>" + note + related
        cards.append(
            '<div style="background:#ffffff;border:1px solid #e2e8f0;border-radius:10px;padding:16px;margin:14px 0">'
            + head + body + "</div>"
        )
    return (
        '<div style="background:#f8fafc;padding:18px 10px;font-family:Segoe UI,Arial,sans-serif;color:#0f172a">'
        '<div style="max-width:680px;margin:0 auto">'
        '<div style="font-size:20px;font-weight:700">SEBI circular digest</div>'
        f'<div style="color:#64748b;font-size:13px">{_e(day)} &middot; {len(states)} new circular(s)</div>'
        + "".join(cards)
        + '<div style="color:#94a3b8;font-size:12px;margin-top:16px">Generated automatically by SEBI Circular Assistant. '
        "Summaries are produced by an LLM and may miss details. Not legal or financial advice. "
        "Always check the original circular.</div></div></div>"
    )