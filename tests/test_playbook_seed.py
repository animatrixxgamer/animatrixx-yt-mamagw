"""The Channel Playbook must land on first boot and then never touch the db again.

The point of the seed is that a deploy configures the owner account by itself,
while anything changed later through the bot's menus survives every restart.
"""

import importlib.util
import os
import sys
from pathlib import Path

import pytest

BOT_PATH = Path(__file__).resolve().parent.parent / "bot.py"
UID = 8018626840


def _load_bot(db_path):
    """Import bot.py pointed at a throwaway database."""
    os.environ.setdefault("SKIP_AUTO_INSTALL", "1")
    os.environ.setdefault("BOT_TOKEN", "123456789:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA")
    os.environ.setdefault("OWNER_ID", "1")
    # Set before the import (bot.py resolves STORAGE_DIR at module level, and
    # seeds there too) and put back right after so other suites are unaffected.
    previous = os.environ.get("STORAGE_DIR")
    os.environ["STORAGE_DIR"] = str(db_path.parent)
    if "yt_dlp" not in sys.modules:
        try:
            import yt_dlp  # noqa: F401
        except ImportError:
            stub = __import__("types").ModuleType("yt_dlp")
            stub.YoutubeDL = object
            sys.modules["yt_dlp"] = stub

    spec = importlib.util.spec_from_file_location("bot_playbook_test", BOT_PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules["bot_playbook_test"] = module
    try:
        spec.loader.exec_module(module)
    finally:
        if previous is None:
            os.environ.pop("STORAGE_DIR", None)
        else:
            os.environ["STORAGE_DIR"] = previous

    module.DB_FILE = db_path
    module.init_db()
    return module


@pytest.fixture()
def bot(tmp_path):
    module = _load_bot(tmp_path / "bot_data.db")
    # A database that already has the marker would answer "nothing to do", so
    # every test starts from an unseeded one - the real first-boot case.
    module.db_query("DELETE FROM users")
    module.db_query("DELETE FROM settings")
    return module


def _user(bot):
    return bot.row_to_dict(
        "SELECT last_description, last_tags, default_privacy, desc_template, "
        "creator_line_template, source_line_template, shorts_tag "
        "FROM users WHERE user_id = ?", (UID,))


class TestFirstBoot:
    def test_seeds_the_owner_account(self, bot):
        applied = bot.seed_playbook()

        assert applied, "first boot should report what it wrote"
        row = _user(bot)
        assert row["last_description"] == bot.PLAYBOOK_DESCRIPTION
        assert row["last_tags"] == bot.PLAYBOOK_TAGS
        assert row["default_privacy"] == "public"
        assert row["desc_template"] == bot.PLAYBOOK_DESC_TEMPLATE
        assert row["creator_line_template"] == "Original creator: {creator}"
        assert row["source_line_template"] == "Source: {source_url}"
        assert row["shorts_tag"] == "shorts"

    def test_marks_the_database_as_seeded(self, bot):
        bot.seed_playbook()
        assert bot.get_setting(bot.PLAYBOOK_MARKER_KEY) == bot.PLAYBOOK_VERSION

    def test_applies_the_cadence_to_existing_sources(self, bot):
        bot.db_query(
            "INSERT INTO tiktok_sources (user_id, handle, interval_seconds) "
            "VALUES (?, 'someone', 3600)", (UID,))

        bot.seed_playbook()

        row = bot.db_query("SELECT interval_seconds, max_per_run, privacy_status "
                           "FROM tiktok_sources WHERE user_id = ?", (UID,), fetch=True)
        assert row[0] == (86400, 1, "public")

    def test_creates_the_user_row_when_missing(self, bot):
        bot.seed_playbook()
        assert bot.db_query("SELECT 1 FROM users WHERE user_id = ?", (UID,), fetch=True)


class TestIdempotency:
    def test_second_run_writes_nothing(self, bot):
        bot.seed_playbook()
        assert bot.seed_playbook() == []

    def test_menu_changes_survive_a_restart(self, bot):
        bot.seed_playbook()
        # ...the owner then changes things by hand in the bot's menus.
        bot.save_user_desc_template(UID, "")
        bot.save_user_shorts_tag(UID, "off")
        bot.db_query("UPDATE users SET default_privacy = 'private', last_tags = ? "
                     "WHERE user_id = ?", ("only,my,tags", UID))

        assert bot.seed_playbook() == []  # what the next deploy does

        row = _user(bot)
        assert row["desc_template"] == ""
        assert row["shorts_tag"] == "off"
        assert row["default_privacy"] == "private"
        assert row["last_tags"] == "only,my,tags"

    def test_a_different_playbook_version_runs_once_more(self, bot, monkeypatch):
        bot.seed_playbook()
        monkeypatch.setattr(bot, "PLAYBOOK_VERSION", "v9")
        monkeypatch.setattr(bot, "PLAYBOOK_PRIVACY", "unlisted")

        assert bot.seed_playbook()
        assert _user(bot)["default_privacy"] == "unlisted"
        assert bot.get_setting(bot.PLAYBOOK_MARKER_KEY) == "v9"


class TestSourcesAddedAfterTheSeed:
    """A channel re-added by hand after a deploy must still get the cadence."""

    def test_a_channel_added_after_the_seed_gets_the_cadence(self, bot):
        bot.seed_playbook()

        bot.add_source(UID, "creator", "https://www.tiktok.com/@creator", "chan")

        row = bot.db_query("SELECT interval_seconds, max_per_run FROM tiktok_sources "
                          "WHERE user_id = ?", (UID,), fetch=True)
        assert row[0] == (86400, 1)

    def test_an_explicit_interval_still_wins(self, bot):
        bot.seed_playbook()

        bot.add_source(UID, "creator", "https://www.tiktok.com/@creator", "chan",
                       interval_seconds=3600)

        row = bot.db_query("SELECT interval_seconds FROM tiktok_sources "
                          "WHERE user_id = ?", (UID,), fetch=True)
        assert row[0][0] == 3600

    def test_other_accounts_keep_the_global_poll_default(self, bot):
        bot.seed_playbook()

        bot.add_source(222, "other", "https://www.tiktok.com/@other", "chan")

        row = bot.db_query("SELECT interval_seconds FROM tiktok_sources "
                          "WHERE user_id = 222", fetch=True)
        assert row[0][0] is None

    def test_an_unseeded_database_seeds_nothing_extra(self, bot):
        bot.add_source(UID, "creator", "https://www.tiktok.com/@creator", "chan")

        row = bot.db_query("SELECT interval_seconds FROM tiktok_sources "
                          "WHERE user_id = ?", (UID,), fetch=True)
        assert row[0][0] is None
