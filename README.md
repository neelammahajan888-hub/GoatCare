## GoatCare — Goat Deworming & Vaccination Reminder System

GoatCare is a Flask + SQLite farm-management application. It includes account authentication, herd records, deworming and vaccination schedules, reminders, invoices with PDF export, reports and farm settings.

## Requirements

- Windows 11 (or another OS), Python 3.10+
- VS Code (optional)
- Internet access during installation for Python packages and CDN-hosted Chart.js / Font Awesome assets

## Windows 11 setup (PowerShell)

Open PowerShell in the folder containing `app.py`:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
python -c "import secrets; print(secrets.token_hex(32))"
```

Copy the generated random value into `.env` as `SECRET_KEY=...`. Keep `.env` private and never commit it to GitHub. Then initialise the database and start the app:

```powershell
python database.py
python app.py
```

Open <http://127.0.0.1:5000> and register your farm account. For a local demonstration, `FLASK_DEBUG=1` may be used in `.env`; keep it `0` for normal use. Set `COOKIE_SECURE=1` only when the application is served over HTTPS.

### PowerShell activation policy

If PowerShell blocks activation, run this in the current terminal only, then activate again:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned
.\.venv\Scripts\Activate.ps1
```

## Modules

- **Authentication:** registration, username/email login, password hashing, session login/logout, CSRF-protected POST requests and protected pages.
- **My Herd:** add, view, edit, delete, search and filter goats. IDs are generated per account (`G-0001`, etc.).
- **Deworming / Vaccination:** per-goat treatment history, edit/delete, next-due dates and status labels (upcoming, due today, overdue, completed).
- **Reminders:** date checks run when the dashboard/reminders page loads; in-app notifications are deduplicated and can be marked read. No paid messaging service is used.
- **Billing:** multiple line items, invoice numbering, discounts, optional GST, amount paid/balance, payment status, print and PDF download. Currency is INR (₹).
- **Reports:** herd-by-breed, monthly treatment history, invoice totals and treatment history.
- **Settings:** farm profile and optional invoice GST preference.

## Veterinary note

GoatCare is a record-keeping and reminder tool, not a veterinary decision system. It does not prescribe medicines, dosages, vaccines or intervals. Enter treatment details and schedules confirmed by a qualified veterinarian and follow product labels and local veterinary guidance.

## Database and data safety

The SQLite database is stored at `instance/goatcare.db` by default. It is created automatically when the app starts; `python database.py` can initialise it separately. Existing database tables are retained. Additive startup migrations add invoice payment tracking and user settings without deleting existing records. To use a separate database, set `GOATCARE_DATABASE` to its path before launching. The distributable ZIP does not include a local database file: the uploaded database contained a registered account but no goat records, so a fresh empty database is created on first launch to avoid bundling account information. Keep your original database backup separately if you need that login.

Back up `instance/goatcare.db` regularly. Do not share a database containing real farmer/customer information publicly. Every application query for a user's goats, treatments, invoices and notifications is scoped to the logged-in user; foreign keys are enabled for application connections.

## Troubleshooting

- **`ModuleNotFoundError`:** activate `.venv` and run `pip install -r requirements.txt`.
- **PowerShell script blocked:** use the process-scoped execution-policy command above.
- **Session resets after restart:** set a stable, private `SECRET_KEY` in `.env`.
- **PDF download unavailable:** ensure `reportlab` installed successfully with `pip install -r requirements.txt`.
- **Port 5000 is busy:** stop the other process or change the port in the `app.run(...)` line at the bottom of `app.py`.
- **Charts/icons missing:** Chart.js and Font Awesome are loaded from CDNs, so check internet connectivity.
- **Database locked:** close other app instances using the same SQLite file and retry.

## Security / deployment

This is a college-project/local demonstration application. Before public deployment, use HTTPS, a production WSGI server, a stable secret key, secure cookie settings, backups, rate limiting, and a reviewed deployment configuration. Do not expose Flask's development server to the public internet.

## Testing

Run the automated tests from the project directory:

```powershell
python -m unittest discover -s tests -v
```

The tests use a temporary SQLite database and do not modify the included farm database.
