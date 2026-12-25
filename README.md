# Voice-to-post drafter

Turn a saved voice-call or voice-memo transcript into X draft candidates. Each draft is a cleaned sentence the speaker actually said. The tool does not post.

## Run

```bash
python3 scripts/voice_to_post.py examples/sample-call.txt --voice examples/voice_profile.json
```

That is a dry run. Add `--write --out drafts.json` to save the candidates locally.

## What it keeps

- Only lines labeled `User:`, including relayed lines written as `the call: User:`. A blank line ends that turn, so a lookup prompt written under the quote is not treated as speech.
- Filler words such as "um" and "uh" are removed. No new wording is added.
- Lines about divorce, debt, legal matters, or health are held back unless `--include-sensitive` is passed.
- The voice profile rejects banned phrases, DM invites, outbound links in the main post, and posts over 280 weighted characters.

The example transcript is synthetic.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

No tokens are required. Nothing in this repo talks to X.
