"""Uploads must not look like spam: clean titles, few tags, spaced posts.

The bot mirrors TikTok into YouTube, and the raw caption (hashtag soup plus
the video id) used to ship as the title while every upload landed in the same
minute. These tests pin the cleanup and the spacing helper.
"""

import importlib.util
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

BOT_PATH = Path(__file__).resolve().parent.parent / "bot.py"


def _load_bot(db_path):
    os.environ.setdefault("SKIP_AUTO_INSTALL", "1")
    os.environ.setdefault("BOT_TOKEN", "123456789:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA")
    os.environ.setdefault("OWNER_ID", "1")
    previous = os.environ.get("STORAGE_DIR")
    os.environ["STORAGE_DIR"] = str(db_path.parent)
    if "yt_dlp" not in sys.modules:
        try:
            import yt_dlp  # noqa: F401
        except ImportError:
            stub = __import__("types").ModuleType("yt_dlp")
            stub.YoutubeDL = object
            sys.modules["yt_dlp"] = stub

    spec = importlib.util.spec_from_file_location("bot_metadata_test", BOT_PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules["bot_metadata_test"] = module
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
    return _load_bot(tmp_path / "bot_data.db")


class TestTitleCleanup:
    def test_strips_hashtags_and_the_tiktok_id(self, bot):
        title = bot.clean_video_title(
            "#coldest #coldestmoments #viral #cold #fyp 7709167406668631309")
        assert title == "coldest coldestmoments cold"

    def test_keeps_the_words_of_a_real_caption(self, bot):
        title = bot.clean_video_title(
            "he really said that #anime #edit https://tiktok.com/@x/video/1 7712345678901234567")
        assert title == "he really said that"

    def test_falls_back_when_only_tags_remain(self, bot):
        assert bot.clean_video_title("#fyp #viral 7709167406668631309", "creator") == "@creator edit"
        assert bot.clean_video_title("", "") == "New edit"

    def test_truncates_on_a_word_boundary(self, bot):
        title = bot.clean_video_title("word " * 40, "creator")
        assert len(title) <= 90
        assert not title.endswith("wor")


class TestTags:
    def test_caps_and_dedupes(self, bot):
        tags = bot.limit_tags("anime,edit,anime,Anime,shorts,gaming,extra", 5)
        assert tags == "anime,edit,shorts,gaming,extra"

    def test_keeps_a_handful_from_a_caption(self, bot):
        tags = bot.extract_hashtags("#fyp #animeedit #relatable #edit #aura #coldest #x")
        assert tags.count(",") <= 4
        assert "fyp" not in tags


class TestDescription:
    def test_trimmed_to_a_few_lines_and_hashtags(self, bot):
        blob = ("#one #two #three #four #five #six\n" + "line two\n" + "line three\n" + "line four")
        block = bot.short_description_block(blob, max_chars=30, max_hashtags=3)
        assert "#four" not in block
        assert "line three" not in block


class TestAutoPostSpacing:
    def test_first_auto_post_is_not_delayed(self, bot):
        bot.db_query("INSERT INTO users (user_id, username) VALUES (7, 'x')")
        assert bot.next_autopost_slot(7, 240) is None

    def test_the_next_one_waits_for_the_gap(self, bot):
        bot.db_query("INSERT INTO users (user_id, username) VALUES (7, 'x')")
        previous = datetime.utcnow() - timedelta(minutes=10)
        bot.db_query(
            "INSERT INTO upload_jobs (user_id, channel_id, title, source, status, created_at) "
            "VALUES (7, 'chan', 'first', 'tiktok', 'completed', ?)",
            (previous.isoformat(),))

        slot = datetime.fromisoformat(bot.next_autopost_slot(7, 240))

        assert slot >= previous + timedelta(minutes=239)
