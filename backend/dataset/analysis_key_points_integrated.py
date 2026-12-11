"""
Decision extraction.

Tries Claude (Anthropic API) first, for high-quality extraction that also
reuses topic names across meetings so decision history links up correctly.
If no ANTHROPIC_API_KEY is set (or the call fails), falls back to a
regex/keyword rule-based extractor so the prototype still runs and demos
completely offline / without any API key.
"""
import os
import re
import json
from typing import List, Dict, Optional
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")
MODEL = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5")

# Optional few-shot examples. Put the JSONL file in backend/dataset/.
DATASET_PATH = Path(__file__).parent / "dataset" / "meeting_key_points_training.jsonl"


def _load_key_point_examples() -> List[Dict]:
    examples: List[Dict] = []
    if not DATASET_PATH.exists():
        print(f"[analysis] Key Points dataset not found at {DATASET_PATH}; using prompt without examples")
        return examples
    try:
        with DATASET_PATH.open("r", encoding="utf-8") as dataset_file:
            for line in dataset_file:
                if line.strip():
                    item = json.loads(line)
                    if isinstance(item, dict):
                        examples.append(item)
        print(f"[analysis] Loaded {len(examples)} Key Points training examples")
    except Exception as exc:  # noqa: BLE001
        print(f"[analysis] Could not load Key Points dataset; continuing without examples: {exc}")
    return examples


KEY_POINT_EXAMPLES = _load_key_point_examples()


def _build_key_point_few_shot_messages(limit: int = 3) -> List[Dict[str, str]]:
    """Convert dataset transcript/key-point pairs into single-message examples."""
    few_shot: List[Dict[str, str]] = []
    for example in KEY_POINT_EXAMPLES:
        input_messages = example.get("input", [])
        output_points = example.get("output", {}).get("key_points", [])
        if not isinstance(input_messages, list) or not isinstance(output_points, list):
            continue
        for transcript_item in input_messages:
            if not isinstance(transcript_item, dict):
                continue
            speaker = str(transcript_item.get("username", "")).strip()
            timestamp = str(transcript_item.get("timestamp", "")).strip()
            original_message = str(transcript_item.get("message", "")).strip()
            if not speaker or not original_message:
                continue
            matching_point = next(
                (point for point in output_points
                 if isinstance(point, dict)
                 and str(point.get("speaker", "")).strip() == speaker
                 and str(point.get("timestamp", "")).strip() == timestamp
                 and str(point.get("point", "")).strip()),
                None,
            )
            if not matching_point:
                continue
            few_shot.append({
                "role": "user",
                "content": f"Known decision topics: none\nNew message:\n[{timestamp}] {speaker}: {original_message}",
            })
            few_shot.append({
                "role": "assistant",
                "content": json.dumps({
                    "decisions": [],
                    "key_points": [{
                        "point_text": str(matching_point["point"]).strip(),
                        "evidence_quote": original_message,
                    }],
                }, ensure_ascii=False),
            })
            if len(few_shot) >= limit * 2:
                return few_shot
    return few_shot

SYSTEM_PROMPT = """You are a meeting-decision extraction engine.
Given a meeting transcript (lines formatted "Speaker: text", sometimes with
a [MM:SS] timestamp), extract every DECISION that was made or changed.

You will also be given a list of already-known topics from earlier meetings.
If a decision in this transcript is about the same subject as an existing
topic, reuse that EXACT topic string so history links up. Otherwise invent a
short new topic name (2-4 words, e.g. "Database Technology").

Return ONLY a JSON array (no markdown fences, no prose) where each item has:
{
  "topic": string,
  "decision_text": string,        // the thing that was decided, short
  "reason": string or null,       // why, if stated
  "issue": string or null,        // problem that triggered the change, if any
  "owner": string or null,        // person responsible/committed, if stated
  "evidence_quote": string,       // the exact sentence supporting this decision (<=25 words)
  "evidence_speaker": string or null,
  "evidence_timestamp": string or null  // e.g. "18:42" if present in the transcript, else null
}
If there are no decisions, return [].
"""


def _call_claude(transcript: str, existing_topics: List[str]) -> Optional[List[Dict]]:
    if not ANTHROPIC_API_KEY:
        return None
    try:
        import anthropic

        client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
        user_prompt = (
            f"Known topics so far: {existing_topics if existing_topics else 'none yet'}\n\n"
            f"Transcript:\n{transcript}"
        )
        resp = client.messages.create(
            model=MODEL,
            max_tokens=1500,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": user_prompt}],
        )
        text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
        text = text.strip()
        text = re.sub(r"^```(json)?|```$", "", text, flags=re.MULTILINE).strip()
        data = json.loads(text)
        if isinstance(data, list):
            return data
        return None
    except Exception as exc:  # noqa: BLE001 — any failure just triggers the rule-based fallback
        print(f"[analysis] Claude extraction failed, falling back to rules: {exc}")
        return None


# --- Rule-based fallback -----------------------------------------------

DECISION_PATTERNS = [
    r"we(?:'ll| will)? (?:decided|decide) to (?:use |go with |move to )?(.+)",
    r"let'?s (?:use|move to|go with) (.+)",
    r"we(?:'ll| will)? go with (.+)",
    r"we(?:'ll| will)? use (.+)",
    r"(?:decided|deciding) (?:to use|on) (.+)",
]
ISSUE_PATTERNS = [
    r"(?:performance|there'?s an?|the) (?:could be an? )?issue(?:s)? (?:is |could be |with )?(.*)",
    r"(.*)(?:could be|is) an? (?:issue|problem|concern)",
    r"problem with (.+)",
]
REASON_TRIGGERS = ["because", "since", "due to", "so that", "expected"]

TOPIC_KEYWORDS = {
    "Database Technology": ["sql", "mysql", "postgres", "postgresql", "database", "db"],
}


def _guess_topic(text: str, existing_topics: List[str]) -> str:
    lower = text.lower()
    for topic, keywords in TOPIC_KEYWORDS.items():
        if any(k in lower for k in keywords):
            return topic
    # try to match an existing topic by shared significant word
    words = {w for w in re.findall(r"[a-zA-Z]{4,}", lower)}
    for topic in existing_topics:
        topic_words = {w.lower() for w in re.findall(r"[a-zA-Z]{4,}", topic)}
        if words & topic_words:
            return topic
    # fall back to a new topic derived from the decision text itself
    key_words = re.findall(r"[A-Za-z]{4,}", text)
    return " ".join(key_words[:3]).title() if key_words else "General Decision"


def _extract_with_rules(transcript: str, existing_topics: List[str]) -> List[Dict]:
    results: List[Dict] = []
    lines = [l.strip() for l in transcript.splitlines() if l.strip()]

    last_issue = None

    for line in lines:
        m = re.match(r"(?:\[(?P<ts>[\d:]+)\]\s*)?(?P<speaker>[^:]+):\s*(?P<text>.+)", line)
        if not m:
            continue
        speaker = m.group("speaker").strip()
        text = m.group("text").strip()
        timestamp = m.group("ts")
        lower = text.lower()

        # issue detection
        for pat in ISSUE_PATTERNS:
            im = re.search(pat, lower)
            if im:
                last_issue = text
                break

        # decision detection — match case-insensitively but capture from the
        # ORIGINAL-cased text (via matching span), so "React Native", "iOS",
        # "PostgreSQL" etc. keep their real casing instead of being flattened.
        decision_text = None
        for pat in DECISION_PATTERNS:
            dm = re.search(pat, lower)
            if dm:
                start, end = dm.span(1)
                decision_text = text[start:end].strip().rstrip(".!,")
                break

        if decision_text:
            reason = None
            reason_lower = decision_text.lower()
            for trig in REASON_TRIGGERS:
                if trig in reason_lower:
                    idx = reason_lower.index(trig)
                    reason = decision_text[idx + len(trig):].strip(" .,")
                    decision_text = decision_text[:idx].strip(" .,")
                    break
            # trim trailing filler that isn't part of the actual decision
            decision_text = re.sub(r"[,\s]+(going forward|from now on|for now)$", "", decision_text, flags=re.IGNORECASE)
            # strip any leftover trailing punctuation/whitespace
            decision_text = decision_text.strip(" .,")

            topic = _guess_topic(decision_text + " " + (last_issue or ""), existing_topics)

            results.append(
                {
                    "topic": topic,
                    "decision_text": decision_text[:1].upper() + decision_text[1:] if decision_text else decision_text,
                    "reason": reason,
                    "issue": last_issue,
                    "owner": speaker,
                    "evidence_quote": text,
                    "evidence_speaker": speaker,
                    "evidence_timestamp": timestamp,
                }
            )
            last_issue = None  # consumed

    return results


# --- Public entry point --------------------------------------------------

def analyze_transcript(transcript: str, existing_topics: List[str]) -> List[Dict]:
    llm_result = _call_claude(transcript, existing_topics)
    if llm_result is not None:
        return llm_result
    return _extract_with_rules(transcript, existing_topics)


# --- Automatic analysis for each newly sent meeting message -----------------
def analyze_message_insights(message: str, existing_topics: List[str]) -> Dict:
    """Return decisions and important key points for one new speaker message."""
    system_prompt = """You analyze one new message from a team meeting. Extract only information explicitly supported by the message.
Return ONLY valid JSON with this shape:
{"decisions": [{"topic": string, "decision_text": string, "reason": string|null, "issue": string|null, "owner": string|null, "evidence_quote": string, "evidence_speaker": string|null, "evidence_timestamp": string|null}], "key_points": [{"point_text": string, "evidence_quote": string}]}
A decision is a clear choice or agreement. A key point is a useful task, deadline, concern, requirement, plan, risk, update, or important fact that is not already a decision. Summarize meaning in simple English instead of copying the whole message. Preserve the speaker and timestamp in the evidence when available. Keep suggestions separate from confirmed decisions. Do not invent names, dates, owners, or commitments. Ignore greetings and filler. If neither exists, return empty arrays. Reuse an existing topic when relevant.
"""
    if ANTHROPIC_API_KEY:
        try:
            import anthropic
            client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
            prompt = f"Known decision topics: {existing_topics if existing_topics else 'none'}\nNew message:\n{message}"
            example_messages = _build_key_point_few_shot_messages(limit=3)
            request_messages = example_messages + [{"role": "user", "content": prompt}]
            response = client.messages.create(
                model=MODEL,
                max_tokens=1400,
                system=system_prompt,
                messages=request_messages,
            )
            raw = "".join(block.text for block in response.content if getattr(block, "type", "") == "text").strip()
            raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.IGNORECASE).strip()
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                decisions = parsed.get("decisions", [])
                points = parsed.get("key_points", [])
                return {
                    "decisions": decisions if isinstance(decisions, list) else [],
                    "key_points": points if isinstance(points, list) else [],
                }
        except Exception as exc:  # noqa: BLE001
            print(f"[analysis] Message-level AI failed; using rule fallback: {exc}")

    decisions = _extract_with_rules(message, existing_topics)
    points = []
    parsed_line = re.match(r"(?:\[(?P<ts>[\d:]+)\]\s*)?(?P<speaker>[^:]+):\s*(?P<text>.+)", message.strip())
    message_text = parsed_line.group("text").strip() if parsed_line else message.strip()
    lower = message_text.lower()
    important_terms = (
        "deadline", "by friday", "by monday", "by tomorrow", "due date", "we need", "must ",
        "should ", "action item", "i will", "i'll ", "we will", "we'll ", "agreed", "agree to",
        "important", "priority", "risk", "concern", "problem", "issue", "blocker", "requirement",
        "goal", "plan", "schedule", "budget", "launch", "deliver", "complete", "responsible",
        "assign", "follow up", "follow-up", "meeting at", "review on", "target",
    )
    if not decisions and len(message_text) >= 18 and any(term in lower for term in important_terms):
        clean = " ".join(message_text.split()).strip()
        points.append({"point_text": clean[:500], "evidence_quote": clean[:1000]})
    return {"decisions": decisions, "key_points": points}
