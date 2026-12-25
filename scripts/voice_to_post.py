#!/usr/bin/env python3
"""Turn a saved voice-call or voice-memo transcript into X draft candidates.

Drafts are built only from the speaker's own words. The tool never posts,
never calls a network, and writes nothing unless --write is passed.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

FILLERS = re.compile(
    r"\b(um+|uh+|erm|you know|like,|i mean,|sort of|kind of)\b[, ]*",
    re.IGNORECASE,
)
SPEAKER = re.compile(r"^(?:the call:\s*)?(User|Assistant|Sven)\s*:\s*(.*)$")
SENSITIVE = re.compile(
    r"\b(divorce|divorced|custody|debt|declined|hospital|diagnos|suicide|"
    r"lawyer|attorney|evict|bankrupt)\b",
    re.IGNORECASE,
)
URL = re.compile(r"https?://\S+")
SENTENCE = re.compile(r"(?<=[.!?])\s+")


def weighted_len(text: str) -> int:
    n = len(text)
    for url in URL.findall(text):
        n -= len(url)
        n += 23
    return n


def load_transcript(path: Path) -> str:
    raw = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".json":
        data = json.loads(raw)
        turns = data.get("turns") if isinstance(data, dict) else data
        if not isinstance(turns, list):
            raise SystemExit("JSON transcript has no turns list")
        lines = []
        for turn in turns:
            if not isinstance(turn, dict):
                continue
            role = str(turn.get("role") or turn.get("speaker") or "").strip()
            text = str(turn.get("text") or turn.get("content") or "").strip()
            if not text:
                continue
            label = "User" if role.lower() in {"user", "benjamin", "ben"} else "Assistant"
            lines.append(f"{label}: {text}")
        return "\n".join(lines)
    return raw


def user_utterances(text: str) -> list[str]:
    utterances: list[str] = []
    current: list[str] = []
    in_user = False
    for line in text.splitlines():
        match = SPEAKER.match(line.strip())
        if match:
            if in_user and current:
                utterances.append(" ".join(current).strip())
            current = []
            in_user = match.group(1) == "User"
            if in_user and match.group(2).strip():
                spoken = match.group(2).strip()
                if len(spoken) >= 2 and spoken[0] == spoken[-1] and spoken[0] in {'"', "'"}:
                    spoken = spoken[1:-1].strip()
                if spoken:
                    current.append(spoken)
            continue
        stripped = line.strip()
        if not stripped:
            if in_user and current:
                utterances.append(" ".join(current).strip())
            current = []
            in_user = False
            continue
        if stripped.startswith("Voice call (") or stripped.startswith("===") or stripped.startswith("POST-CALL") or stripped.startswith("---"):
            if in_user and current:
                utterances.append(" ".join(current).strip())
            current = []
            in_user = False
            continue
        if in_user and stripped:
            current.append(stripped)
    if in_user and current:
        utterances.append(" ".join(current).strip())
    return [u for u in utterances if u]


def clean_speech(text: str) -> str:
    cleaned = FILLERS.sub("", text)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,")
    cleaned = re.sub(r"\s+([,.!?])", r"\1", cleaned)
    cleaned = cleaned.strip()
    if cleaned:
        cleaned = cleaned[0].upper() + cleaned[1:]
    return cleaned


def sentences(text: str) -> list[str]:
    parts = [p.strip() for p in SENTENCE.split(text) if p.strip()]
    return parts or ([text] if text else [])


def concrete_hits(text: str, terms: list[str]) -> int:
    low = text.lower()
    return sum(1 for term in terms if re.search(rf"\b{re.escape(term.lower())}\b", low))


def lint(text: str, voice: dict) -> list[str]:
    errors = []
    limit = int(voice.get("max_weighted_chars", 280))
    if weighted_len(text) > limit:
        errors.append(f"over {limit} weighted characters ({weighted_len(text)})")
    if not voice.get("allow_links_in_main", False) and URL.search(text):
        errors.append("outbound link in main post")
    low = text.lower()
    for phrase in voice.get("banned_phrases", []):
        if phrase.lower() in low:
            errors.append(f"banned phrase: {phrase}")
    for pattern in voice.get("dm_patterns", []):
        if re.search(pattern, text, re.IGNORECASE):
            errors.append("DM invite")
            break
    if voice.get("require_concrete") and concrete_hits(text, voice.get("concrete_terms", [])) == 0:
        errors.append("no concrete term from the voice profile")
    if "\u2014" in text:
        errors.append("em dash")
    return errors


def build_drafts(utterances: list[str], voice: dict, include_sensitive: bool, limit: int) -> dict:
    accepted = []
    rejected = []
    seen = set()
    for utterance in utterances:
        cleaned = clean_speech(utterance)
        for sentence in sentences(cleaned):
            key = sentence.lower()
            if key in seen:
                continue
            seen.add(key)
            reasons = []
            if len(sentence.split()) < 6:
                reasons.append("too short to stand as a post")
            if SENSITIVE.search(sentence) and not include_sensitive:
                reasons.append("sensitive topic held back")
            reasons.extend(lint(sentence, voice))
            item = {
                "source_quote": sentence,
                "main_text": sentence,
                "weighted_chars": weighted_len(sentence),
                "reasons": reasons,
            }
            if reasons:
                rejected.append(item)
            else:
                accepted.append(item)
            if len(accepted) >= limit:
                return {"drafts": accepted, "rejected": rejected}
    return {"drafts": accepted, "rejected": rejected}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("transcript", type=Path)
    parser.add_argument("--voice", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=Path("voice-drafts.json"))
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument("--include-sensitive", action="store_true")
    parser.add_argument("--write", action="store_true", help="write the draft file; default is dry-run")
    args = parser.parse_args(argv)

    voice = json.loads(args.voice.read_text(encoding="utf-8"))
    utterances = user_utterances(load_transcript(args.transcript))
    result = build_drafts(utterances, voice, args.include_sensitive, args.limit)
    result["tool"] = "voice-to-post-drafter 0.1.0"
    result["source"] = args.transcript.name
    result["user_turns"] = len(utterances)
    result["posted"] = False
    payload = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
    if args.write:
        args.out.write_text(payload, encoding="utf-8")
        print(f"wrote {len(result['drafts'])} drafts to {args.out}")
    else:
        sys.stdout.write(payload)
        print(f"dry-run: {len(result['drafts'])} drafts, nothing written", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
