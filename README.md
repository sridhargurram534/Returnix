# ShelfSense AI · Library Workspace

React and Tailwind frontend with a Python Flask API and SQLite storage.

## Start locally

Open two terminals in this folder:

```powershell
python app.py
```

```powershell
npm.cmd run dev
```

The frontend runs at `http://localhost:3000` (Vite uses the next free port if 3000 is occupied). The API runs at `http://127.0.0.1:5000`. It creates `instance/shelfsense.db`, 200 synthetic member profiles, and 500 catalog records on first run. Set `PORT` or `SHELF_DB` to override the API port or database path.

## API

- `GET /api/health` — service status
- `GET /api/dashboard` — dashboard counts and recent loans
- `GET /api/loans?q=...&status=...` — circulation search and filtering
- `GET /api/members` — active member choices for circulation
- `POST /api/members` — add a member profile
- `PATCH /api/members/<id>/reminders` — update recorded email/SMS consent
- `GET /api/books?q=...&page=1&limit=50` — search and page through copies
- `POST /api/books` — add a title and assign copy IDs and rack slots
- `GET /api/copies/<copy_code>` — trace the copy, rack slot, condition, and loan history
- `POST /api/copies/<copy_code>/scan` — record a QR/barcode scan in the audit log
- `POST /api/loans/issue` — issue `{ "copy_code": "LIB-101-1", "member_id": 1 }`
- `POST /api/loans/<id>/return` — return a copy and calculate its fine
- `POST /api/loans/<id>/inspection` — save a return photo and request a vision estimate
- `POST /api/inspections/<id>/review` — save staff approval or rejection of a damage estimate
- `GET /api/reminders/overview` — provider readiness, consent counts, and reminder preview
- `python scripts/run_reminders.py` — dispatch reminders currently due
- `POST /api/assistant/interpret` — safe, read-only request lookup
- `GET /api/audit` — recent staff action log

Issue checks follow member-type loan periods and limits, overdue status, and the ₹100 balance threshold. Returns calculate progressive daily rates, skip Sundays and configured holidays, make the first two late open days free, apply the public and waiting-list multipliers, and cap the combined fine at the book reference price. A return photo can be stored locally or in a private Supabase Storage bucket. OpenAI vision returns a damage estimate for staff review; the fine is only posted after staff approve the percentage. Without an OpenAI key, the photo is saved for manual review.

## Notes

## Return photos, vision, and reminders

Copy `.env.example` to `.env` and fill in only the services you want to enable. Restart Flask after changing environment values. The Supabase migration creates a private `return-inspections` bucket; apply it to the chosen Supabase project before setting `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY`. Keep the service role key on the backend and out of browser variables. If these values are blank, photos are stored under ignored `instance/return_photos/` on the local machine.

Set `OPENAI_API_KEY` to request a vision estimate. The response is treated as an estimate, never a posted fine. Staff review is required and the approved damage charge is calculated from the book reference price.

For email, set `RESEND_API_KEY` and a verified `REMINDER_FROM_EMAIL`. For SMS, set Twilio account credentials and either `TWILIO_FROM_NUMBER` or `TWILIO_MESSAGING_SERVICE_SID`. The schedule is two days before due, on the due date, then daily while overdue. Channels are opt-in and synthetic demo profiles are always excluded. Schedule `python scripts/run_reminders.py` once daily with Windows Task Scheduler or cron; running the command dispatches real messages for opted-in members when credentials are configured.

The working app database remains SQLite at `instance/shelfsense.db`. Supabase is currently used only as optional private photo storage; the migration does not move catalog, member, or loan records into Supabase Postgres. The reminder log, inspection metadata, member channel consent, fine approval, and audit events are stored in SQLite.

Seed records are demonstration data. The 500 reference records were downloaded into `seed_catalog.json` from the [Open Library Search API](https://openlibrary.org/dev/docs/api/search). The 200 member profiles are synthetic and are not eligible for outbound reminders. The scan dialog uses the browser `BarcodeDetector` API when available and always includes manual copy ID lookup as a fallback.

The 500 reference records were downloaded into `seed_catalog.json` from the [Open Library Search API](https://openlibrary.org/dev/docs/api/search). Records include title, author, subject, first publication year, ISBN when available, copy ID, rack slot, availability, and an Open Library source link. The 200 member profiles are synthetic demo records and do not represent real people. The scan dialog uses the browser `BarcodeDetector` API when available and always includes manual copy ID lookup as a fallback.
