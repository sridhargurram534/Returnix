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
- `GET /api/books?q=...&page=1&limit=50` — search and page through copies
- `POST /api/books` — add a title and assign copy IDs and rack slots
- `GET /api/copies/<copy_code>` — trace the copy, rack slot, condition, and loan history
- `POST /api/copies/<copy_code>/scan` — record a QR/barcode scan in the audit log
- `POST /api/loans/issue` — issue `{ "copy_code": "LIB-101-1", "member_id": 1 }`
- `POST /api/loans/<id>/return` — return a copy and calculate its fine
- `POST /api/assistant/interpret` — safe, read-only request lookup
- `GET /api/audit` — recent staff action log

Issue checks follow member-type loan periods and limits, overdue status, and the ₹100 balance threshold. Returns calculate progressive daily rates, skip Sundays and configured holidays, make the first two late open days free, apply the public and waiting-list multipliers, and cap fines at the book price. Damage charges require an explicit confirmation field. The API does not make phone calls, send reminders, or use a live AI provider.

## Notes

Seed records are demonstration data. Member and book list/add flows are connected. Staff authentication, outbound reminders, phone calls, photo-based damage review, and live AI tool calling are not connected yet.

The 500 reference records were downloaded into `seed_catalog.json` from the [Open Library Search API](https://openlibrary.org/dev/docs/api/search). Records include title, author, subject, first publication year, ISBN when available, copy ID, rack slot, availability, and an Open Library source link. The 200 member profiles are synthetic demo records and do not represent real people. The scan dialog uses the browser `BarcodeDetector` API when available and always includes manual copy ID lookup as a fallback.
