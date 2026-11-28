#!/usr/bin/env python3
"""Write the Channel Playbook into one Telegram account's bot.py settings.

Since bot.py gained a first-boot seed (``seed_playbook``), a normal deploy
already writes these values once by itself. This script is for forcing them
onto an account again by hand — a database that was seeded long ago, or a
second Telegram id. The columns below are the ones bot.py reads for uploads
and imports; keep them in sync with bot.py's PLAYBOOK_* constants.

    python apply_playbook.py                 # 8018626840
    python apply_playbook.py --tg-id 123     # another account
    python apply_playbook.py --show          # print current values
    python apply_playbook.py --db /data/bot_data.db

The database is resolved the way bot.py resolves it: --db, then STORAGE_DIR,
DATA_DIR, RAILWAY_VOLUME_MOUNT_PATH, then ./storage/bot_data.db. Run it once
after the bot has started (the bot creates and migrates the schema on boot).
Re-running is safe: it only writes the playbook fields.
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from pathlib import Path

DEFAULT_TG_ID = 8018626840

# One line + 3-4 hashtags, no motivational block. Swap the genre hashtag per
# video (#gojo, #eldenring, #marvelrivals ...); keep the rest.
DESCRIPTION = "daily anime & gaming edits · which one hit harder 👇\n\n#animeedit #relatable #edit"
TAGS = "anime edit,anime shorts,gaming edit,relatable,edit"
PRIVACY = "public"
DESC_TEMPLATE = "{title}\n\n#animeedit #relatable #edit"
CREATOR_LINE = "Original creator: {creator}"
SOURCE_LINE = "Source: {source_url}"
SHORTS_TAG = "shorts"

# Auto-posting cadence: one video a day, never a burst.
SOURCE_INTERVAL_SECONDS = 86400

FIELDS = ("last_description", "last_tags", "default_privacy", "desc_template",
          "creator_line_template", "source_line_template", "shorts_tag")


def resolve_db(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit).expanduser()
    for var in ("STORAGE_DIR", "DATA_DIR", "RAILWAY_VOLUME_MOUNT_PATH"):
        value = (os.environ.get(var) or "").strip()
        if value:
            return Path(value) / "bot_data.db"
    return Path(__file__).resolve().parent / "storage" / "bot_data.db"


def show(cur: sqlite3.Cursor, uid: int) -> None:
    row = cur.execute(
        f"SELECT {', '.join(FIELDS)} FROM users WHERE user_id = ?", (uid,)
    ).fetchone()
    print(f"\nSettings for Telegram id {uid}:")
    if not row:
        print("  (no user row yet — run without --show to create it)")
        return
    for name, value in zip(FIELDS, row):
        print(f"  {name:<24} {repr(value) if value else '(off)'}")


def apply(cur: sqlite3.Cursor, uid: int) -> list[str]:
    cur.execute(
        "INSERT OR IGNORE INTO users (user_id, username, status, created_at) "
        "VALUES (?, '', 'free', datetime('now'))",
        (uid,),
    )
    cur.execute(
        """UPDATE users
              SET last_description = ?, last_tags = ?, default_privacy = ?,
                  desc_template = ?, creator_line_template = ?,
                  source_line_template = ?, shorts_tag = ?
            WHERE user_id = ?""",
        (DESCRIPTION, TAGS, PRIVACY, DESC_TEMPLATE, CREATOR_LINE,
         SOURCE_LINE, SHORTS_TAG, uid),
    )
    changed = [f"users row {uid}: description, tags, privacy, 4 templates"]

    if cur.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                   "AND name='tiktok_sources'").fetchone():
        count = cur.execute(
            "UPDATE tiktok_sources SET interval_seconds = ?, max_per_run = 1, "
            "stagger_minutes = 0, privacy_status = ? WHERE user_id = ?",
            (SOURCE_INTERVAL_SECONDS, PRIVACY, uid),
        ).rowcount
        if count:
            changed.append(f"{count} auto-post source(s): 1/day, 1 per check, public")
    return changed


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Write the Channel Playbook into one Telegram account's settings.")
    parser.add_argument("--tg-id", type=int, default=DEFAULT_TG_ID)
    parser.add_argument("--db", default=None, help="path to bot_data.db")
    parser.add_argument("--show", action="store_true",
                        help="print current values and exit")
    args = parser.parse_args()

    db_path = resolve_db(args.db)
    # Checked before connecting: sqlite3.connect() would happily create an
    # empty database whose settings the bot would never read.
    if not db_path.exists():
        print(f"❌ No database at {db_path}\n"
              "   Point --db / STORAGE_DIR at the volume and start the bot once "
              "so it creates the database, then re-run.", file=sys.stderr)
        return 1

    conn = sqlite3.connect(str(db_path))
    cur = conn.cursor()
    try:
        if args.show:
            show(cur, args.tg_id)
            return 0
        changed = apply(cur, args.tg_id)
        conn.commit()
        show(cur, args.tg_id)
    except sqlite3.OperationalError as exc:
        print(f"❌ {exc}\n   Start the bot once so it migrates the database.",
              file=sys.stderr)
        return 1
    finally:
        conn.close()

    print("\nApplied:")
    for line in changed:
        print(f"  • {line}")
    print("\nNext upload preview:")
    print("  title       <per video>  e.g. he didn't check who he was talking to")
    print(f"  tags        {TAGS}")
    print(f"  privacy     {PRIVACY}")
    print(f"  description {DESCRIPTION.splitlines()[0]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
