"""A permanently banned song is never used; a plan naming it gets another allowed song."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import render as R  # noqa: E402

CAT = {"songs": [
    {"id": "m01", "name": "Snowfall", "vibe": "sad love", "tg_message_id": 11},
    {"id": "m02", "name": "Velas Negras", "vibe": "dark villain", "tg_message_id": 12},
    {"id": "m44", "name": "Britney Spears - Criminal", "vibe": "dark", "tg_message_id": 13},
    {"id": "m45", "name": "FUNK CRIMINAL SLOWED", "vibe": "hype", "tg_message_id": 14},
]}


class SongDenylist(unittest.TestCase):
    def test_banned_song_detected(self):
        for s in ("Britney Spears - Criminal", "Britney Spears Criminal", "Britney Spears - Criminal (Slowed)"):
            self.assertTrue(R.song_banned(s), s)
        self.assertTrue(R.song_entry_banned(CAT["songs"][2]))

    def test_other_songs_allowed(self):
        self.assertFalse(R.song_banned("FUNK CRIMINAL SLOWED"))
        self.assertFalse(R.song_banned("Britney Spears - Toxic"))
        self.assertFalse(R.song_entry_banned(CAT["songs"][3]))

    def test_plan_naming_banned_song_gets_mood_matching_allowed_song(self):
        rep = R.mood_replacement_song(CAT, {"song": {"catalog_id": "m44", "name": "Britney Spears - Criminal",
                                                     "mood": "smooth villain dark"}})
        self.assertIsNotNone(rep)
        self.assertEqual(rep["id"], "m02")
        self.assertFalse(R.song_entry_banned(rep))

    def test_render_path_swaps_and_never_fetches_banned_song(self):
        src = open(os.path.join(ROOT, "scripts", "render.py")).read()
        self.assertIn('not song_banned(plan["song"].get("name"))', src)
        self.assertIn('song_entry_banned(entry)', src)
        self.assertLess(src.index("G:banned->swap"), src.index('m = await c.get_messages(ch["Music_Vault"]'))


if __name__ == "__main__":
    unittest.main()
