"""Send due email/SMS reminders for opted-in members."""
from __future__ import annotations

import json

from app import dispatch_due_reminders


if __name__ == '__main__':
    print(json.dumps(dispatch_due_reminders(), indent=2))
