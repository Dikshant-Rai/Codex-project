# Monthwise

A local monthly expenditure tracker built with Python's standard-library HTTP server and SQLite. Pydantic validates submitted data. The app stores its database in `data/expenditures.sqlite3`.

## Run

Requires Python 3.10+ and Pydantic 2 (already present in this environment).

```powershell
python app.py
```

The app opens at <http://127.0.0.1:8000>. Stop it with `Ctrl+C`. Set the `CURRENCY` and `CURRENCY_SYMBOL` constants near the top of `app.py` to use a different currency.
