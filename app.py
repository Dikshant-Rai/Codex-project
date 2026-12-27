from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse
import html
import sqlite3
import webbrowser

from pydantic import BaseModel, Field, ValidationError, field_validator

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "expenditures.sqlite3"
CURRENCY = "USD"
CURRENCY_SYMBOL = "$"
CATEGORIES = ["Housing", "Food", "Transport", "Bills", "Health", "Shopping", "Entertainment", "Other"]


class ProfileInput(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=3, max_length=254)

    @field_validator("name", mode="before")
    @classmethod
    def clean_name(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("email", mode="before")
    @classmethod
    def check_email(cls, value):
        if not isinstance(value, str):
            raise ValueError("Enter a valid email address.")
        value = value.strip()
        local, at, domain = value.partition("@")
        if not at or not local or not domain or "." not in domain or any(ch.isspace() for ch in value):
            raise ValueError("Enter a valid email address.")
        return value


class ExpenseInput(BaseModel):
    amount: Decimal = Field(gt=0, max_digits=10, decimal_places=2)
    category: str
    expense_date: date
    note: str = Field(default="", max_length=500)

    @field_validator("category")
    @classmethod
    def valid_category(cls, value):
        if value not in CATEGORIES:
            raise ValueError("Choose a category from the list.")
        return value

    @field_validator("note", mode="before")
    @classmethod
    def clean_note(cls, value):
        return value.strip() if isinstance(value, str) else value


def connect():
    DATA_DIR.mkdir(exist_ok=True)
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    return db


def initialize():
    with connect() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS profile (
            id INTEGER PRIMARY KEY CHECK (id = 1), name TEXT NOT NULL,
            email TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS expenditure (
            id INTEGER PRIMARY KEY AUTOINCREMENT, amount_minor INTEGER NOT NULL CHECK (amount_minor > 0),
            currency_code TEXT NOT NULL, category TEXT NOT NULL, expense_date TEXT NOT NULL,
            note TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_expenditure_date ON expenditure(expense_date);
        """)


def esc(value):
    return html.escape(str(value), quote=True)


def page(title, content, active=""):
    nav = f'''<header class="topbar"><a class="brand" href="/dashboard"><span class="brand-mark">m</span> monthwise</a>
    <nav><a class="{'current' if active == 'add' else ''}" href="/add">Add expense</a><a class="{'current' if active == 'dashboard' else ''}" href="/dashboard">Dashboard</a></nav></header>'''
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
    <title>{esc(title)} · monthwise</title><link rel="stylesheet" href="/style.css"></head><body>{nav}<main>{content}</main>
    <footer>Private by design · Your data stays on this device</footer></body></html>'''


def profile_form(profile=None, error=""):
    profile = profile or {"name": "", "email": ""}
    message = f'<div class="alert" role="alert">{esc(error)}</div>' if error else ""
    content = f'''<section class="setup-shell"><div class="eyebrow">YOUR PERSONAL MONEY SPACE</div><h1>Make room for clarity.</h1>
    <p class="lede">A small place to keep track of where your money goes, month by month.</p><div class="card form-card"><h2>Set up your profile</h2><p class="muted">Just you, on this device. No password needed.</p>{message}
    <form method="post" action="/profile"><label for="name">Your name</label><input id="name" name="name" required maxlength="100" autocomplete="name" value="{esc(profile['name'])}" placeholder="e.g. Alex Morgan">
    <label for="email">Email address</label><input id="email" name="email" type="email" required autocomplete="email" value="{esc(profile['email'])}" placeholder="you@example.com">
    <button class="button primary full" type="submit">Save profile <span aria-hidden="true">→</span></button></form></div></section>'''
    return page("Profile setup", content)


def add_form(error="", values=None, saved=False):
    values = values or {}
    message = '<div class="success" role="status">Expense saved. Nice and tidy.</div>' if saved else (f'<div class="alert" role="alert">{esc(error)}</div>' if error else "")
    choices = "".join(f'<option value="{esc(cat)}" {"selected" if values.get("category") == cat else ""}>{esc(cat)}</option>' for cat in CATEGORIES)
    content = f'''<div class="page-heading"><div><div class="eyebrow">A LITTLE RECORD, A LOT MORE CLARITY</div><h1>Add an expense</h1><p class="lede">Capture it now. Your monthly picture will take shape.</p></div></div>
    <div class="card form-card expense-card">{message}<form method="post" action="/expenses"><div class="field-grid">
    <div class="field wide"><label for="amount">Amount <span class="required">*</span></label><div class="money-input"><span>{CURRENCY_SYMBOL}</span><input id="amount" name="amount" type="number" min="0.01" step="0.01" required placeholder="0.00" value="{esc(values.get('amount', ''))}"></div><small>Amounts are stored in {CURRENCY}.</small></div>
    <div class="field"><label for="category">Category <span class="required">*</span></label><select id="category" name="category" required><option value="">Choose one</option>{choices}</select></div>
    <div class="field"><label for="expense_date">Date <span class="required">*</span></label><input id="expense_date" name="expense_date" type="date" required value="{esc(values.get('expense_date', date.today().isoformat()))}"></div>
    <div class="field wide"><label for="note">Note <span class="optional">OPTIONAL</span></label><textarea id="note" name="note" rows="3" maxlength="500" placeholder="What was it for?">{esc(values.get('note', ''))}</textarea></div></div>
    <div class="form-actions"><button class="button primary" type="submit">Save expense <span aria-hidden="true">→</span></button><a class="button secondary" href="/dashboard">View dashboard</a></div></form></div>'''
    return page("Add expense", content, "add")


def money(minor):
    return f"{CURRENCY_SYMBOL}{minor / 100:,.2f}"


def render_expense(row):
    d = date.fromisoformat(row["expense_date"])
    date_label = f"{d.strftime('%b')} {d.day}"
    detail = f" · {esc(row['note'])}" if row["note"] else ""
    return f'''<article class="expense-row"><div class="expense-icon">{esc(row['category'][:1])}</div><div class="expense-info"><strong>{esc(row['category'])}</strong><span>{date_label}{detail}</span></div><strong class="expense-amount">{money(row['amount_minor'])}</strong></article>'''


def dashboard(month, db):
    year, mon = map(int, month.split("-"))
    first = date(year, mon, 1)
    prev = date(year - (mon == 1), 12 if mon == 1 else mon - 1, 1)
    nxt = date(year + (mon == 12), 1 if mon == 12 else mon + 1, 1)
    start, end = first.isoformat(), nxt.isoformat()
    rows = db.execute("SELECT * FROM expenditure WHERE expense_date >= ? AND expense_date < ? ORDER BY expense_date DESC, id DESC", (start, end)).fetchall()
    total = sum(row["amount_minor"] for row in rows)
    grouped = {}
    for row in rows:
        grouped[row["category"]] = grouped.get(row["category"], 0) + row["amount_minor"]
    max_group = max(grouped.values(), default=1)
    bars = "".join(f'''<div class="category-row"><div class="category-top"><span>{esc(cat)}</span><strong>{money(amount)}</strong></div><div class="bar-track"><div class="bar-fill" style="width:{max(4, amount * 100 // max_group)}%"></div></div></div>''' for cat, amount in sorted(grouped.items(), key=lambda x: -x[1]))
    if not rows:
        transactions = '<div class="empty"><div class="empty-icon">✳</div><h3>A fresh page</h3><p>No expenses recorded this month. Add one whenever you’re ready.</p><a class="button primary" href="/add">Add an expense →</a></div>'
    else:
        items = "".join(render_expense(row) for row in rows)
        transactions = f'<div class="expense-list">{items}</div>'
    profile = db.execute("SELECT name FROM profile WHERE id=1").fetchone()
    name = profile["name"].split()[0] if profile else "there"
    content = f'''<div class="page-heading dashboard-heading"><div><div class="eyebrow">YOUR MONEY, IN PLAIN SIGHT</div><h1>Good to see you, {esc(name)}.</h1><p class="lede">Here’s how your month is looking.</p></div><a class="button primary" href="/add">＋ &nbsp;Add expense</a></div>
    <section class="month-switcher"><a class="month-arrow" href="/dashboard?month={prev.strftime('%Y-%m')}" aria-label="Previous month">←</a><h2>{first.strftime('%B %Y')}</h2><a class="month-arrow" href="/dashboard?month={nxt.strftime('%Y-%m')}" aria-label="Next month">→</a></section>
    <section class="summary-grid"><div class="card total-card"><div class="card-label">TOTAL SPENT</div><div class="total-amount">{money(total)}</div><div class="total-caption">{len(rows)} {"expense" if len(rows) == 1 else "expenses"} this month</div><div class="total-decoration">◌</div></div>
    <div class="card categories-card"><div class="card-title-row"><h2>By category</h2><span class="subtle">{len(grouped)} categories</span></div>{bars if bars else '<div class="category-empty">Your category totals will show up here.</div>'}</div></section>
    <section class="activity-section"><div class="card-title-row"><div><div class="eyebrow">THE DETAILS</div><h2>Recent expenses</h2></div><span class="subtle">{len(rows)} entries</span></div>{transactions}</section>'''
    return page("Dashboard", content, "dashboard")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        print(f"[{self.log_date_time_string()}] {fmt % args}")

    def send_html(self, body, status=200):
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def redirect(self, path):
        self.send_response(303)
        self.send_header("Location", path)
        self.end_headers()

    def form_data(self):
        size = min(int(self.headers.get("Content-Length", "0")), 10000)
        return {key: values[0] for key, values in parse_qs(self.rfile.read(size).decode("utf-8"), keep_blank_values=True).items()}

    def do_GET(self):
        path = urlparse(self.path)
        if path.path == "/style.css":
            css = (BASE_DIR / "style.css").read_bytes()
            self.send_response(200); self.send_header("Content-Type", "text/css; charset=utf-8"); self.send_header("Content-Length", str(len(css))); self.end_headers(); self.wfile.write(css); return
        try:
            with connect() as db:
                profile = db.execute("SELECT * FROM profile WHERE id=1").fetchone()
                if path.path == "/":
                    self.redirect("/add" if profile else "/profile")
                elif path.path == "/profile": self.send_html(profile_form(dict(profile) if profile else None))
                elif path.path == "/add":
                    if not profile: self.redirect("/profile")
                    else: self.send_html(add_form())
                elif path.path == "/dashboard":
                    if not profile: self.redirect("/profile")
                    else:
                        query = parse_qs(path.query).get("month", [date.today().strftime("%Y-%m")])[0]
                        try: datetime.strptime(query, "%Y-%m")
                        except ValueError: query = date.today().strftime("%Y-%m")
                        self.send_html(dashboard(query, db))
                else: self.send_html(page("Not found", '<div class="empty"><h1>Page not found</h1><a href="/">Go home</a></div>'), 404)
        except sqlite3.Error as exc:
            self.send_html(page("Database unavailable", f'<div class="alert">The local database could not be opened or updated. Check that the project folder is writable.<br><small>{esc(exc)}</small></div>'))

    def do_POST(self):
        path = urlparse(self.path).path
        try:
            form = self.form_data()
            with connect() as db:
                if path == "/profile":
                    try: profile = ProfileInput.model_validate(form)
                    except ValidationError as exc:
                        errors = "; ".join((e["loc"][0].replace("_", " ").capitalize() + ": " + e["msg"].replace("Value error, ", "")) for e in exc.errors())
                        self.send_html(profile_form(form, errors)); return
                    now = datetime.now().isoformat(timespec="seconds")
                    db.execute("INSERT INTO profile (id,name,email,created_at,updated_at) VALUES (1,?,?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name,email=excluded.email,updated_at=excluded.updated_at", (profile.name, str(profile.email), now, now))
                    self.redirect("/add")
                elif path == "/expenses":
                    if not db.execute("SELECT id FROM profile WHERE id=1").fetchone(): self.redirect("/profile"); return
                    try: expense = ExpenseInput.model_validate(form)
                    except (ValidationError, InvalidOperation) as exc:
                        errors = "; ".join((e["loc"][0].replace("_", " ").capitalize() + ": " + e["msg"].replace("Value error, ", "")) for e in exc.errors())
                        self.send_html(add_form(errors, form)); return
                    minor = int((expense.amount * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
                    now = datetime.now().isoformat(timespec="seconds")
                    db.execute("INSERT INTO expenditure (amount_minor,currency_code,category,expense_date,note,created_at,updated_at) VALUES (?,?,?,?,?,?,?)", (minor, CURRENCY, expense.category, expense.expense_date.isoformat(), expense.note or None, now, now))
                    self.send_html(add_form(saved=True))
                else: self.send_html(page("Not found", "Page not found."), 404)
        except sqlite3.Error as exc:
            self.send_html(page("Database unavailable", f'<div class="alert">We couldn’t save that to your local database. Check that the project folder is writable. {esc(exc)}</div>'))


def main():
    try: initialize()
    except sqlite3.Error as exc:
        print(f"Could not initialize local database at {DB_PATH}: {exc}")
        return
    server = ThreadingHTTPServer(("127.0.0.1", 8000), Handler)
    print(f"Monthwise is ready at http://127.0.0.1:8000  (database: {DB_PATH})")
    try:
        webbrowser.open("http://127.0.0.1:8000")
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping Monthwise.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
