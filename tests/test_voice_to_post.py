import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import voice_to_post as v  # noqa: E402

VOICE = json.loads((ROOT / "examples" / "voice_profile.json").read_text())
SAMPLE = ROOT / "examples" / "sample-call.txt"


class VoiceToPostTests(unittest.TestCase):
    def test_extracts_only_user_turns(self):
        turns = v.user_utterances(SAMPLE.read_text())
        self.assertEqual(len(turns), 4)
        self.assertTrue(all("approval queue" in t or t == "Yeah." or "dry-run" in t or "divorce" in t for t in turns))
        self.assertFalse(any("What should the draft queue" in t for t in turns))

    def test_strips_fillers_without_inventing_words(self):
        cleaned = v.clean_speech("Um, the daily draft queue should lint every draft.")
        self.assertNotIn("Um", cleaned)
        self.assertIn("daily draft queue", cleaned)

    def test_sample_keeps_concrete_user_lines(self):
        result = v.build_drafts(v.user_utterances(SAMPLE.read_text()), VOICE, False, 5)
        texts = [d["main_text"] for d in result["drafts"]]
        self.assertTrue(any("voice profile" in t for t in texts))
        self.assertTrue(any("dry-run" in t for t in texts))
        for draft in result["drafts"]:
            self.assertEqual(draft["main_text"], draft["source_quote"])
            self.assertLessEqual(draft["weighted_chars"], 280)

    def test_sensitive_line_is_held_back(self):
        result = v.build_drafts(v.user_utterances(SAMPLE.read_text()), VOICE, False, 5)
        blob = json.dumps(result["drafts"])
        self.assertNotIn("divorce", blob)
        held = [r for r in result["rejected"] if "sensitive topic held back" in r["reasons"]]
        self.assertEqual(len(held), 1)

    def test_short_ack_is_rejected(self):
        result = v.build_drafts(["Yeah."], VOICE, False, 5)
        self.assertEqual(result["drafts"], [])
        self.assertTrue(result["rejected"])

    def test_link_in_main_is_rejected(self):
        result = v.build_drafts(
            ["The repo is ready at https://github.com/BenFrohman/x-draft-queue for the CLI."],
            VOICE,
            False,
            5,
        )
        self.assertEqual(result["drafts"], [])
        self.assertTrue(any("outbound link" in r for item in result["rejected"] for r in item["reasons"]))

    def test_banned_phrase_is_rejected(self):
        result = v.build_drafts(
            ["This CLI is a game-changer for the draft queue workflow."],
            VOICE,
            False,
            5,
        )
        self.assertEqual(result["drafts"], [])

    def test_dm_invite_is_rejected(self):
        result = v.build_drafts(
            ["Send me a DM about the draft queue CLI and tests."],
            VOICE,
            False,
            5,
        )
        self.assertEqual(result["drafts"], [])

    def test_json_turns(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "call.json"
            path.write_text(json.dumps({
                "turns": [
                    {"role": "assistant", "text": "Ready?"},
                    {"role": "user", "text": "The test suite for the draft queue CLI passed cleanly."},
                ]
            }))
            turns = v.user_utterances(v.load_transcript(path))
            self.assertEqual(turns, ["The test suite for the draft queue CLI passed cleanly."])

    def test_dry_run_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out.json"
            proc = subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "voice_to_post.py"), str(SAMPLE),
                 "--voice", str(ROOT / "examples" / "voice_profile.json"), "--out", str(out)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertFalse(out.exists())
            data = json.loads(proc.stdout)
            self.assertFalse(data["posted"])
            self.assertGreaterEqual(len(data["drafts"]), 1)

    def test_write_creates_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out.json"
            proc = subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "voice_to_post.py"), str(SAMPLE),
                 "--voice", str(ROOT / "examples" / "voice_profile.json"), "--out", str(out), "--write"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            data = json.loads(out.read_text())
            self.assertFalse(data["posted"])


    def test_part_headers_are_not_user_speech(self):
        text = (
            "User: The draft queue CLI stays dry-run until I approve the post.\n"
            "Voice call (abc, 10m, part 2/9): header should not become a draft\n"
            "Assistant: Noted.\n"
        )
        turns = v.user_utterances(text)
        self.assertEqual(len(turns), 1)
        self.assertNotIn("Voice call", turns[0])

    def test_relayed_call_export_user_lines(self):
        text = (
            '--- [TURN 1 | RELAYED FROM CALL] ---\n'
            'the call: User: "Um, the daily draft queue should lint every draft against the voice profile."\n'
            '\n'
            'Assistant: Noted.\n'
        )
        turns = v.user_utterances(text)
        self.assertEqual(turns, ["Um, the daily draft queue should lint every draft against the voice profile."])
        result = v.build_drafts(turns, VOICE, False, 5)
        self.assertEqual(len(result["drafts"]), 1)
        self.assertFalse(result["drafts"][0]["main_text"].startswith('"'))

    def test_relayed_lookup_prompt_is_not_user_speech(self):
        text = (
            'the call: User: "The draft queue CLI stays dry-run until I approve the post."\n'
            '\n'
            'Search publicly available information about the draft queue CLI.\n'
        )
        turns = v.user_utterances(text)
        self.assertEqual(turns, ["The draft queue CLI stays dry-run until I approve the post."])

if __name__ == "__main__":
    unittest.main()
