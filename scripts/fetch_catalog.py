"""Download a local 500-work prototype snapshot from Open Library Search API."""
import json
import time
import urllib.parse
import urllib.request
from pathlib import Path

SUBJECTS = [
    'fiction', 'computer_science', 'science', 'history', 'education', 'business',
    'psychology', 'mathematics', 'engineering', 'literature', 'design', 'health',
    'philosophy', 'art', 'economics', 'technology', 'children', 'environment',
]
FIELDS = 'key,title,author_name,first_publish_year,subject,isbn'
works = {}
for subject in SUBJECTS:
    query = urllib.parse.urlencode({'q': f'subject:{subject}', 'fields': FIELDS, 'limit': 100})
    url = f'https://openlibrary.org/search.json?{query}'
    req = urllib.request.Request(url, headers={'User-Agent': 'ShelfSensePrototype/1.0 (local student library demo)'})
    try:
        with urllib.request.urlopen(req, timeout=25) as response:
            docs = json.load(response).get('docs', [])
        for doc in docs:
            title = (doc.get('title') or '').strip()
            author = ', '.join(doc.get('author_name', [])[:3]) or 'Unknown author'
            key = (title.casefold(), author.casefold())
            if title and key not in works:
                works[key] = {
                    'title': title[:240], 'author': author[:240], 'subject': subject.replace('_', ' ').title(),
                    'year': doc.get('first_publish_year'), 'isbn': next((x for x in doc.get('isbn', []) if len(x) in (10, 13)), ''),
                    'source_key': doc.get('key', ''),
                }
        print(f'{subject}: {len(works)} unique records')
        time.sleep(.15)
    except Exception as exc:
        print(f'Skipping {subject}: {exc}')
    if len(works) >= 500:
        break

records = list(works.values())[:500]
if len(records) < 500:
    raise SystemExit(f'Only fetched {len(records)} unique works; no incomplete seed file written.')
destination = Path(__file__).resolve().parents[1] / 'seed_catalog.json'
destination.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding='utf-8')
print(f'Wrote {len(records)} works to {destination}')
