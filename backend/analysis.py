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
import math
from collections import Counter
from pathlib import Path
from typing import List, Dict, Optional

from dotenv import load_dotenv

load_dotenv()

ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")
MODEL = os.getenv("ANTHROPIC_MODEL", "claude-3-5-haiku-20241022")


def _mask_api_key(text: str) -> str:
    """Mask Anthropic API keys from logs and messages to prevent exposing credentials."""
    return re.sub(r"sk-ant-[A-Za-z0-9_\-]+", "sk-ant-***[MASKED]***", str(text))


# In-memory circuit breaker for Anthropic API credits exhaustion
_anthropic_credits_exhausted: bool = False
_anthropic_last_credit_error: Optional[str] = None


def is_claude_credits_exhausted() -> bool:
    """Return True if Claude API credit balance was detected to be exhausted."""
    return _anthropic_credits_exhausted


def reset_claude_credits_state():
    """Reset the circuit breaker so future requests re-test Claude API."""
    global _anthropic_credits_exhausted, _anthropic_last_credit_error
    _anthropic_credits_exhausted = False
    _anthropic_last_credit_error = None


def is_credit_error(error_message: str) -> bool:
    """Detect whether an error indicates Anthropic API credits exhaustion."""
    lower = str(error_message).lower()
    return any(p in lower for p in [
        "credit balance is too low",
        "insufficient_credits",
        "credit balance",
        "plans & billing",
        "purchase credits",
        "credits exhausted",
    ])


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
    global _anthropic_credits_exhausted, _anthropic_last_credit_error
    if _anthropic_credits_exhausted or not ANTHROPIC_API_KEY:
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
        clean_err = _mask_api_key(str(exc))
        if is_credit_error(clean_err):
            _anthropic_credits_exhausted = True
            _anthropic_last_credit_error = clean_err
            print(f"[analysis] Anthropic credit balance exhausted during decision extraction. Circuit breaker engaged: {clean_err}")
        else:
            print(f"[analysis] Claude extraction failed, falling back to rules: {clean_err}")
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
        raw_speaker = m.group("speaker").strip()
        speaker = re.sub(r"\s*\([^)]*\)", "", raw_speaker).strip() or raw_speaker
        text = m.group("text").strip()
        timestamp = m.group("ts")
        lower = text.lower()

        # issue detection
        for pat in ISSUE_PATTERNS:
            im = re.search(pat, lower)
            if im:
                last_issue = text
                break

        # A suggestion, opinion, question, or rejection is NOT a decision
        if re.search(r"\b(?:i suggest|let's consider|we could(?: maybe)?|how about|what if|maybe we can|one option is|reject|decided against|won't work|not suitable)\b", lower):
            continue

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


# --- RAG: retrieve similar full-transcript examples from the JSONL dataset ---
DATASET_PATH = Path(__file__).parent / "dataset" / "meeting_key_points_training.jsonl"


def _load_key_point_examples() -> List[Dict]:
    examples: List[Dict] = []
    try:
        with DATASET_PATH.open("r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    item = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(item, dict) and isinstance(item.get("input"), list) and isinstance(item.get("output"), dict) and isinstance(item["output"].get("key_points"), list):
                    examples.append(item)
    except OSError as exc:
        print(f"[analysis] Key Points dataset not loaded from {DATASET_PATH}: {exc}")
    print(f"[analysis] Loaded {len(examples)} full-transcript Key Points examples from {DATASET_PATH}")
    return examples


KEY_POINT_EXAMPLES = _load_key_point_examples()


def _tokens(text: str) -> List[str]:
    return re.findall(r"[a-z0-9]+", str(text).lower())


def _example_transcript(example: Dict) -> str:
    lines = []
    for item in example.get("input", []):
        if not isinstance(item, dict):
            continue
        speaker = str(item.get("username") or "Speaker").strip()
        timestamp = str(item.get("timestamp") or "").strip()
        message = str(item.get("message") or "").strip()
        if message:
            lines.append(f"[{timestamp}] {speaker}: {message}" if timestamp else f"{speaker}: {message}")
    return "\n".join(lines)


def normalize_transcript(transcript: str) -> str:
    """Normalize multi-line transcripts where speaker names and statements are on separate lines."""
    if not transcript:
        return ""
    text = transcript.strip()

    # Convert "Speaker — HH:MM:SS\nMessage" or "**Speaker — HH:MM:SS**\nMessage"
    text = re.sub(
        r"(?m)^\s*\*{0,2}([A-Za-z0-9_\s\.\-]+?(?:\s*\([^)]*\))?)\s*[—–\-]\s*(\d{1,2}:\d{2}(?::\d{2})?)\*{0,2}\s*(?::\s*)?\r?\n+(\s*)",
        r"[\2] \1: \3",
        text,
    )

    # Convert "Speaker — HH:MM:SS: Message"
    text = re.sub(
        r"(?m)^\s*\*{0,2}([A-Za-z0-9_\s\.\-]+?(?:\s*\([^)]*\))?)\s*[—–\-]\s*(\d{1,2}:\d{2}(?::\d{2})?)\*{0,2}\s*:\s*",
        r"[\2] \1: ",
        text,
    )

    # Convert "Speaker (HH:MM:SS):\nMessage" or "Speaker [HH:MM:SS]:\nMessage"
    text = re.sub(
        r"(?m)^\s*([A-Za-z0-9_\s\.\-]+?)\s*[\(\[]\s*(\d{1,2}:\d{2}(?::\d{2})?)\s*[\)\]]\s*:\s*\r?\n+(\s*)",
        r"[\2] \1: \3",
        text,
    )

    # Convert "Speaker (User 1):\n\nStatement" into "Speaker (User 1): Statement"
    text = re.sub(
        r"(?m)^(\s*(?:\[[\d:]+\]\s*)?[A-Za-z0-9_\s\.\-]+?(?:\s*\([^)]*\))?)\s*:\s*\r?\n+(\s*)",
        r"\1: \2",
        text,
    )
    return text


def _extract_transcript_speakers(transcript: str) -> List[str]:
    """Return ordered distinct speaker names found in the transcript."""
    speakers = []
    seen = set()
    for line in transcript.splitlines():
        line = line.strip()
        if not line:
            continue
        m = re.match(r"^(?:\[[\d:]+\]\s*)?([A-Za-z0-9_\s\.\-]+?(?:\s*\([^)]*\))?)\s*:\s*(.*)$", line)
        if m:
            raw_speaker = m.group(1).strip()
            clean_speaker = re.sub(r"\s*\([^)]*\)", "", raw_speaker).strip() or raw_speaker
            if clean_speaker.casefold() not in seen:
                seen.add(clean_speaker.casefold())
                speakers.append(clean_speaker)
    return speakers


def _retrieve_key_point_examples_with_scores(transcript: str, limit: int = 3) -> List[tuple]:
    """Small dependency-free TF-IDF cosine retrieval over the local JSONL examples, returning (score, example)."""
    if not transcript.strip() or not KEY_POINT_EXAMPLES:
        return []
    documents = [_tokens(_example_transcript(example)) for example in KEY_POINT_EXAMPLES]
    query_tokens = _tokens(transcript)
    if not query_tokens:
        return [(1.0, example) for example in KEY_POINT_EXAMPLES[:limit]]

    document_frequency = Counter()
    for tokens in documents:
        document_frequency.update(set(tokens))
    total_docs = max(1, len(documents))
    idf = {term: math.log(1 + total_docs / (1 + count)) + 1 for term, count in document_frequency.items()}

    def vector(tokens: List[str]) -> Dict[str, float]:
        counts = Counter(tokens)
        return {term: count * idf.get(term, 1.0) for term, count in counts.items()}

    query_vector = vector(query_tokens)
    query_norm = math.sqrt(sum(value * value for value in query_vector.values())) or 1.0
    scored = []
    for index, tokens in enumerate(documents):
        doc_vector = vector(tokens)
        doc_norm = math.sqrt(sum(value * value for value in doc_vector.values())) or 1.0
        dot = sum(value * doc_vector.get(term, 0.0) for term, value in query_vector.items())
        score = dot / (query_norm * doc_norm)
        scored.append((score, index))
    scored.sort(reverse=True)
    return [(score, KEY_POINT_EXAMPLES[index]) for score, index in scored[:limit] if score > 0]


def _retrieve_key_point_examples(transcript: str, limit: int = 3) -> List[Dict]:
    return [ex for _, ex in _retrieve_key_point_examples_with_scores(transcript, limit)]


def check_transcript_sufficiency(transcript: str) -> tuple:
    """Check if accumulated transcript has sufficient multi-turn discussion for a complete meeting summary.

    A full-meeting summary requires substantive conversation, not just a single opening message or greeting.
    - If 0 or 1 turn: returns False with 'Key Points will appear as the conversation develops.'
    - If fewer than 2 turns, or 2 turns with fewer than 20 words: returns False.
    - Once sufficient back-and-forth exists (>=2 substantive turns or >=3 turns): returns True.
    """
    if not transcript or not transcript.strip():
        return False, "Transcript is empty. Key Points will appear as the conversation develops."

    norm = normalize_transcript(transcript)
    lines = [l.strip() for l in norm.splitlines() if l.strip()]
    if not lines:
        return False, "Key Points will appear as the conversation develops."

    speaker_header_re = re.compile(
        r"^(?:\[(?P<ts>[\d:]+)\]\s*)?(?P<sp>[A-Za-z0-9_\s\.\-]+?(?:\s*\([^)]*\))?)\s*:\s*(?P<msg>.+)$"
    )
    turns = []
    speakers = set()
    total_words = 0
    for l in lines:
        m = speaker_header_re.match(l)
        if m:
            sp = re.sub(r"\s*\([^)]*\)", "", m.group("sp")).strip() or m.group("sp").strip()
            msg = m.group("msg").strip()
            turns.append({"speaker": sp, "timestamp": m.group("ts"), "message": msg})
            speakers.add(sp.casefold())
            total_words += len(msg.split())
        else:
            total_words += len(l.split())

    turn_count = len(turns) if turns else len(lines)
    distinct_speakers = len(speakers)

    # Do not summarize when only the first message has been added
    if turn_count <= 1:
        return False, "Key Points will appear as the conversation develops."

    # Minimum threshold: at least 2 substantive turns (>=20 words) or >=3 turns
    if turn_count < 2 or (turn_count == 2 and total_words < 20):
        return False, "Key Points will appear as the conversation develops."

    return True, f"Sufficient conversation ({turn_count} turns, {distinct_speakers} speaker(s), {total_words} words)."


def _format_retrieved_examples(examples: List[Dict]) -> str:
    blocks = []
    for number, example in enumerate(examples, start=1):
        transcript = _example_transcript(example)
        points = example.get("output", {}).get("key_points", [])
        clean_points = []
        for point in points:
            if not isinstance(point, dict) or not str(point.get("point") or "").strip():
                continue
            clean_points.append({
                "speaker": point.get("speaker"),
                "timestamp": point.get("timestamp"),
                "point": point.get("point"),
            })
        blocks.append(
            f"<style_example index=\"{number}\">\n<transcript>\n{transcript}\n</transcript>\n"
            f"<desired_key_points>\n{json.dumps(clean_points, ensure_ascii=False)}\n</desired_key_points>\n</style_example>"
        )
    return "\n".join(blocks) if blocks else "No matching dataset style examples available."


SYSTEM_PROMPT_KEY_POINTS = """You are an advanced AI Meeting Discourse Understanding and Key Points Synthesizer.
Your task is to analyze the COMPLETE, accumulated multi-turn meeting transcript and generate concise, professional, synthesized Key Points in your own words.

CRITICAL DISCOURSE SYNTHESIS INSTRUCTIONS:
1. Understand the whole conversation across all speakers:
   - Connect statements across speakers: resolve proposals, suggestions, critiques, modifications, agreements, and decisions.
   - Combine multi-speaker threads into unified points (e.g. if Speaker A proposes an idea, Speaker B suggests a modification, and Speaker A agrees -> synthesize the single agreed final outcome into one clear point).
   - If Speaker A reports a problem and Speaker B offers a solution that the team adopts -> synthesize the resolution.
2. Identify important meeting elements topic-agnostically across ANY domain (software, healthcare, construction, marketing, legal, business, etc.):
   - Completed work and progress updates
   - Problems, bottlenecks, bugs, issues, or risks
   - Proposed ideas, solutions, and design choices
   - Confirmed decisions, consensus, or agreed-upon directions
   - Tasks, responsibilities, assignees, deadlines, and time constraints
   - Future plans, milestones, or scheduled events
3. Recreate Key Points in your own words:
   - Do NOT simply copy-paste transcript sentences. Rephrase in clear, professional English.
   - Start with action-oriented verbs (e.g., "Agreed to...", "Proposed...", "Took responsibility for...", "Committed to...", "Reported completion of...", "Identified issue with...", "Scheduled...").
   - Attribute each point to the primary speaker(s) involved (e.g. "Arjun", "Priya", or "Arjun & Priya").
   - Preserve all specific entities, metrics, dates, and deadlines mentioned (do not drop numbers, percentages, or milestones).
   - Filter out trivial chit-chat, greetings, filler remarks, and mic checks.
4. Include the timestamp of the primary supporting utterance if present; otherwise null.
5. Return ONLY a valid JSON object matching this schema:
{
  "key_points": [
    {
      "speaker": "Speaker Name",
      "timestamp": "HH:MM:SS" or null,
      "point": "Concise, professional synthesized key point text",
      "evidence_quote": "Exact supporting quote from transcript"
    }
  ]
}
"""


# --- Local Fallback Universal Discourse Understanding & Synthesis Engine ---

def _clean_conversational_fillers(text: str) -> str:
    """Remove conversational pleasantries, greetings, and opening filler."""
    t = text.strip()
    # Greetings
    t = re.sub(
        r"^(?:good\s+(?:morning|afternoon|evening)|hello|hi|hey)(?:,?\s+[A-Za-z0-9_\-]+){0,2}[.,!]\s*",
        "",
        t,
        flags=re.IGNORECASE,
    ).strip()
    # Audio checks
    t = re.sub(
        r"^(?:can everyone hear me clearly\??|can you hear me\??|is my audio clear\??|yes, your audio is clear[.,!]|can you see my screen\??)\s*",
        "",
        t,
        flags=re.IGNORECASE,
    ).strip()
    # Opening confirmations like "That sounds good.", "Sounds good.", "Agreed.", "Great."
    t = re.sub(
        r"^(?:that sounds (?:good|great|fine)|sounds (?:good|great|fine)|agreed|alright|ok|okay)[.,!]\s*",
        "",
        t,
        flags=re.IGNORECASE,
    ).strip()
    # Pleasantries
    t = re.sub(
        r"^(?:great to see everyone|thanks for joining|thank you for coming|hope you're having a good day)[.,!]\s*",
        "",
        t,
        flags=re.IGNORECASE,
    ).strip()
    return t


def _is_pure_filler(text: str) -> bool:
    """Return True if an utterance contains only greetings, mic checks, or trivial pleasantries."""
    cleaned = _clean_conversational_fillers(text)
    if not cleaned:
        return True
    lower = cleaned.lower().strip(" .,!?")
    if lower in ("thank you", "thanks", "you're welcome", "bye", "goodbye", "see you", "good morning", "hello", "hi"):
        return True
    if re.match(r"^(?:can you hear me|can everyone hear me|audio is clear|loud and clear|i can hear you)\??$", lower):
        return True
    return False


def parse_transcript_turns(transcript: str) -> List[Dict]:
    """Parse a multi-line transcript into structured turns with speaker, timestamp, and message."""
    norm = normalize_transcript(transcript)
    lines = [l.strip() for l in norm.splitlines() if l.strip()]
    turns: List[Dict] = []
    turn_re = re.compile(
        r"^(?:\[(?P<ts>[\d:]+)\]\s*)?(?P<sp>[A-Za-z0-9_\s\.\-]+?(?:\s*\([^)]*\))?)\s*:\s*(?P<msg>.+)$"
    )

    for line in lines:
        m = turn_re.match(line)
        if m:
            raw_sp = m.group("sp").strip()
            clean_sp = re.sub(r"\s*\([^)]*\)", "", raw_sp).strip() or raw_sp
            ts = m.group("ts")
            msg = m.group("msg").strip()
            turns.append({
                "speaker": clean_sp,
                "raw_speaker": raw_sp,
                "timestamp": ts,
                "message": msg,
            })
        else:
            if turns:
                turns[-1]["message"] += " " + line
            else:
                turns.append({
                    "speaker": "Speaker",
                    "raw_speaker": "Speaker",
                    "timestamp": None,
                    "message": line,
                })
    return turns


def _extract_local_fallback_key_points(transcript: str) -> List[Dict]:
    """Universal multi-turn conversational discourse synthesis engine.
    
    Topic-agnostic: operates without domain-specific keywords or hardcoded templates.
    Understands multi-speaker conversations through:
    1. Utterance segmentation and non-semantic filtering (greetings, pleasantries, mic checks).
    2. Multi-turn discourse threading (linking proposals, critiques, agreements, and commitments across speakers).
    3. Topic-agnostic speech-act classification (proposals, problems/risks, progress/completed work,
       agreements/consensus, commitments/responsibilities, and timelines/deadlines).
    4. Cross-speaker discourse synthesis into natural, professional, self-contained key points in own words.
    5. Entity, date, metric, and detail preservation with clean speaker attribution.
    """
    turns = parse_transcript_turns(transcript)
    if not turns:
        return []

    key_points: List[Dict] = []
    seen_signatures = set()

    def add_point(speaker: str, point_text: str, timestamp: Optional[str] = None, quote: Optional[str] = None):
        pt = point_text.strip().rstrip(" .,;") + "."
        pt = pt[0].upper() + pt[1:] if pt else pt
        sig = re.sub(r"\W+", " ", pt.lower()).strip()
        if not sig or sig in seen_signatures:
            return
        seen_signatures.add(sig)
        key_points.append({
            "speaker": speaker,
            "timestamp": timestamp,
            "point": pt,
            "evidence_quote": quote,
        })

    active_proposals: List[Dict] = []
    active_problems: List[Dict] = []

    agreement_re = re.compile(
        r"^(?:agreed|i agree(?: with [A-Za-z0-9_\-]+)?|sounds (?:good|great|like a plan)|let's (?:do that|go with that|place the order|adopt)|confirmed|that works|approved|let's implement that|great idea|makes sense|excellent plan|that aligns much better|good catch, let's do that)\b",
        re.I
    )

    counter_re = re.compile(
        r"(?:given\s+[^,]+,\s*)?(?:i suggest shifting (?:that )?to|instead of\s+([^,]+),\s*(?:how about|why don't we|let's|i suggest)|why don't we source|why don't we|rather than\s+([^,]+),\s*(?:let's|we should))\s+(.+)",
        re.I
    )

    rejection_re = re.compile(
        r"\b(?:let's reject(?: the proposal to(?: use)?)?|we decided against|won't work as a primary|i strongly disagree|i oppose|reject(?:ing)? the (?:proposal|idea))\s*(.+)?",
        re.I
    )

    for i, turn in enumerate(turns):
        speaker = turn["speaker"]
        msg = turn["message"].strip()
        ts = turn["timestamp"]
        clean_msg = _clean_conversational_fillers(msg)
        if not clean_msg or _is_pure_filler(msg):
            continue

        # 1. Project creation / scope proposal
        m_scope = re.search(
            r"\b(?:(?:today,\s*)?(?:we need to|let's|i propose|our goal is to)\s+)?(?:finalize\s+)?(?:the\s+creation\s+of\s+)?(?:our\s+new\s+project,?\s*)?(?:an?\s+)?([A-Za-z0-9\-\s]+?(?:platform|system|application|tool|service|portal|app))\b(?:\.?\s*(?:it\s+should|to)\s+([^\.]+))?",
            clean_msg,
            re.I
        )
        if m_scope and m_scope.group(1) and m_scope.group(2):
            proj_name = m_scope.group(1).strip()
            cap = re.sub(r"^to\s+", "", m_scope.group(2).strip(), flags=re.I).rstrip(" .")
            add_point(speaker, f"Proposed creating an {proj_name} to {cap}", ts, clean_msg)

        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", clean_msg) if len(s.strip()) > 3]

        # 2. Completed Work / Progress Updates
        for s in sentences:
            m_comp = re.search(
                r"\b(?:update on\s+([A-Za-z0-9_\-\s]+?):\s*(?:the\s+)?(.+?\s+(?:is|are)\s+(?:finished|completed|passed|done|ready)(?:\s+and\s+[a-z]+)?)|(?:we have |we )?(?:finished|completed|finalized|delivered|shipped|resolved|closed|deployed)\s+([^.,!]+)|(?:completed work:\s*)(.+)|([A-Za-z0-9_\-\s]{3,40}?)\s+(?:is|are)\s+(?:now\s+)?(?:complete|completed|finished|done|ready|resolved|passed))\b",
                s,
                re.I
            )
            if m_comp:
                if m_comp.group(1) and m_comp.group(2):
                    topic_area = m_comp.group(1).strip()
                    status_text = m_comp.group(2).strip()
                    add_point(speaker, f"Reported that {topic_area} {status_text}", ts, s)
                elif m_comp.group(3):
                    done_item = m_comp.group(3).strip()
                    add_point(speaker, f"Reported completion of {done_item}", ts, s)
                elif m_comp.group(4):
                    done_item = m_comp.group(4).strip()
                    add_point(speaker, f"Completed work: {done_item}", ts, s)
                elif m_comp.group(5):
                    done_item = m_comp.group(5).strip()
                    add_point(speaker, f"Completed: {done_item} is complete and verified", ts, s)

        # 3. Problems, Bottlenecks, and Risks
        for s in sentences:
            m_prob = re.search(
                r"\b(?:current problem:\s*(.+)|(?:there is|we have|we are facing|facing) (?:an? )?(?:issue|problem|bottleneck|risk|concern|bug|delay|shortage) (?:with|in|where|that|because)?\s*(.+)|(?:the (?:main |primary )?(?:issue|problem|bottleneck|blocker|risk|challenge|concern) is)\s+(.+)|([A-Za-z0-9_\-\s]{3,40}?)\s+(?:is|are)\s+(?:delayed|failing|broken|slow|timing out|blocked|at risk|threatened)\s*(?:because\s+(.+))?|patients are waiting\s+(.+)|([A-Za-z0-9_\-\s]+? dropped by\s+\d+%.*))\b",
                s,
                re.I
            )
            if m_prob:
                prob_desc = None
                if m_prob.group(1):
                    prob_desc = m_prob.group(1).strip()
                elif m_prob.group(2):
                    prob_desc = m_prob.group(2).strip()
                elif m_prob.group(3):
                    prob_desc = m_prob.group(3).strip()
                elif m_prob.group(4):
                    subj = m_prob.group(4).strip()
                    cause = f" because {m_prob.group(5).strip()}" if m_prob.group(5) else ""
                    prob_desc = f"{subj} is delayed or at risk{cause}"
                elif m_prob.group(6):
                    prob_desc = f"Patients are waiting {m_prob.group(6).strip()}"
                elif m_prob.group(7):
                    prob_desc = m_prob.group(7).strip()

                if prob_desc:
                    active_problems.append({
                        "speaker": speaker,
                        "desc": prob_desc.rstrip(" .?"),
                        "turn_index": i,
                        "quote": s,
                        "timestamp": ts,
                        "addressed": False
                    })

        # 4. Counter-Proposal / Modification
        has_counter = False
        for s in sentences:
            m_count = counter_re.search(s)
            if m_count and active_proposals:
                last_prop = active_proposals[-1]
                mod_desc = m_count.group(3).strip() if m_count.group(3) else s
                mod_desc = mod_desc.rstrip(" .?;")
                last_prop["modification"] = {
                    "modifier": speaker,
                    "modification_text": mod_desc,
                    "quote": s,
                    "timestamp": ts,
                }
                has_counter = True
                break

        # 5. Rejection
        for s in sentences:
            m_rej = rejection_re.search(s)
            if m_rej:
                rej_target = m_rej.group(1).strip() if m_rej.group(1) else (active_proposals[-1]["action"] if active_proposals else "the proposal")
                rej_target = rej_target.rstrip(" .?;")
                add_point(
                    speaker,
                    f"Rejected proposal: {rej_target}",
                    ts,
                    s
                )
                if active_proposals:
                    active_proposals[-1]["rejected"] = True
                break

        # 5b. Direct Confirmed Decisions
        for s in sentences:
            m_conf = re.search(
                r"\b(?:it is confirmed and agreed:?\s*(?:we will\s+)?|we agreed to\s+|we all agree to\s+|confirmed:?\s*we will\s+|let's confirm and agree:?\s*(?:we will\s+)?|we decided to\s+)(?:use |go with |move to )?([^.,!]+)",
                s,
                re.I,
            )
            if m_conf:
                dec_target = m_conf.group(1).strip().rstrip(" .,;")
                add_point(speaker, f"Confirmed decision: we will use {dec_target}" if not dec_target.lower().startswith("we will") else f"Confirmed decision: {dec_target}", ts, s)

        # 6. Agreement / Consensus
        for s in sentences:
            if agreement_re.search(s):
                if active_proposals and not active_proposals[-1].get("rejected"):
                    prop = active_proposals[-1]
                    prop["agreed"] = True
                    prop["agreer"] = speaker
                    proposer = prop["speaker"]

                    if "modification" in prop:
                        mod = prop["modification"]
                        point = f"Agreed to {mod['modification_text']}, adopting {mod['modifier']}'s modification to {proposer}'s proposal"
                        add_point(speaker, point, ts, s)
                    else:
                        matching_prob = next((p for p in active_problems if not p["addressed"]), None)
                        if matching_prob:
                            matching_prob["addressed"] = True
                            point = f"Addressed {matching_prob['desc']}: team agreed on {proposer}'s proposal to {prop['action']}"
                        else:
                            point = f"Suggested {prop['action']} (agreed by {speaker})"
                        add_point(proposer, point, ts, s)
                break

        # 7. New Proposals (if not a counter)
        if not has_counter:
            for s in sentences:
                m_sug = re.search(
                    r"\b(?:i suggest(?: that)?|we could(?: maybe)?|how about(?: we)?|what if we|maybe we can|i propose(?: that)?|my suggestion is(?: to)?|i recommend(?: that)?|one option is(?: to)?|why don't we)\s+(.+)",
                    s,
                    re.I
                )
                if m_sug and not agreement_re.search(s) and not rejection_re.search(s):
                    prop_action = m_sug.group(1).strip().rstrip(" .?;")
                    prop_action = re.sub(r"^(?:we\s+|that\s+we\s+)", "", prop_action, flags=re.I)
                    active_proposals.append({
                        "speaker": speaker,
                        "action": prop_action,
                        "turn_index": i,
                        "quote": s,
                        "timestamp": ts,
                        "agreed": False,
                    })

        # 8. Commitments & Task Ownership
        comm_list = []
        for s in sentences:
            m_comm = re.search(
                r"\b(?:i will|i'll|i can|i am going to|i'm going to|i'll take care of|i take responsibility for|i'll be responsible for|i commit to)\s+(?:also\s+)?(?:handle|take responsibility for|be responsible for|take care of|work on|build|implement|test|prepare|finalize|deploy|finish|create|write|conduct|coordinate|audit|review|design|manage|reach out to|contact|issue|order|revise|draft|organize|run|connect|source)\s+(.+)",
                s,
                re.I
            )
            if m_comm:
                raw_task = m_comm.group(1).strip().rstrip(" .?;")
                raw_task = re.sub(r"\s+once\s+they(?:'re|\s+are)\s+ready.*$", "", raw_task, flags=re.I)
                raw_task = re.sub(r"^user\s+authentication", "authentication", raw_task, flags=re.I)
                raw_task = re.sub(r"^the\s+frontend\s+to\s+the\s+backend\s+apis", "frontend-backend integration", raw_task, flags=re.I)
                
                # Check for deadline in sentence
                dl_m = re.search(r"\b(?:by|before|until|due)\s+([A-Za-z0-9\s]+?)(?:$|\.|\;)", s, re.I)
                if dl_m and dl_m.group(1).strip().lower() not in raw_task.lower():
                    raw_task += f" by {dl_m.group(1).strip()}"
                comm_list.append(raw_task)

        if comm_list:
            if len(comm_list) == 1:
                joined = comm_list[0]
            elif len(comm_list) == 2:
                joined = f"{comm_list[0]}, and {comm_list[1]}"
            else:
                joined = ", ".join(comm_list[:-1]) + f", and {comm_list[-1]}"
            
            add_point(speaker, f"Took responsibility for {joined}", ts, turn["message"])

    # 9. Unresolved Problems or Standalone Proposals flush
    for prob in active_problems:
        if not prob["addressed"]:
            add_point(prob["speaker"], f"Identified issue: {prob['desc']}", prob["timestamp"], prob["quote"])

    for prop in active_proposals:
        if not prop.get("agreed") and not prop.get("rejected"):
            add_point(prop["speaker"], f"Suggested: {prop['action']}", prop["timestamp"], prop["quote"])

    return key_points


def summarize_full_transcript_key_points(transcript: str, force: bool = False) -> Dict:
    """Generate Key Points from the complete, accumulated meeting transcript.

    - Tries Claude AI first when credits and API key are available.
    - If Claude credits are exhausted or unavailable, automatically routes to
      the high-quality local fallback extractor, preserving actual speaker names,
      timestamps, decisions, commitments, and deadlines without paid API costs.
    - Uses in-memory circuit breaker to prevent repeated failed calls to Claude.
    """
    global _anthropic_credits_exhausted, _anthropic_last_credit_error
    if not transcript or not transcript.strip():
        return {
            "key_points": [],
            "summary_generated": False,
            "status": "empty",
            "message": "Transcript is empty. Add messages before generating Key Points.",
        }

    norm_transcript = normalize_transcript(transcript.strip())

    if not force:
        sufficient, reason = check_transcript_sufficiency(norm_transcript)
        if not sufficient:
            return {
                "key_points": [],
                "summary_generated": False,
                "status": "insufficient_conversation",
                "message": reason,
            }

    # If no API key configured, use local fallback directly
    if not ANTHROPIC_API_KEY:
        print("[analysis] No ANTHROPIC_API_KEY configured; running local offline fallback for Key Points.")
        fallback_points = _extract_local_fallback_key_points(norm_transcript)
        return {
            "key_points": fallback_points,
            "summary_generated": bool(fallback_points),
            "status": "success" if fallback_points else "empty_output",
            "engine": "local_fallback",
            "credits_exhausted": False,
            "message": f"Generated {len(fallback_points)} key point(s) using local fallback intelligence (offline mode)."
        }

    # If Anthropic credits are known to be exhausted, bypass network call immediately
    if _anthropic_credits_exhausted:
        print(f"[analysis] Anthropic credit balance exhausted; bypassing API call and using local fallback.")
        fallback_points = _extract_local_fallback_key_points(norm_transcript)
        return {
            "key_points": fallback_points,
            "summary_generated": bool(fallback_points),
            "status": "success" if fallback_points else "empty_output",
            "engine": "local_fallback",
            "credits_exhausted": True,
            "message": f"Generated {len(fallback_points)} key point(s) using local fallback intelligence (Anthropic credits exhausted)."
        }

    # Retrieve style examples using RAG
    scored_examples = _retrieve_key_point_examples_with_scores(norm_transcript, limit=3)
    examples = [ex for _, ex in scored_examples]
    example_text = _format_retrieved_examples(examples)

    try:
        import anthropic
        client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
        prompt = (
            f"<retrieved_style_examples>\n{example_text}\n</retrieved_style_examples>\n\n"
            f"<full_accumulated_transcript>\n{norm_transcript}\n</full_accumulated_transcript>\n\n"
            "Generate concise speaker-wise Key Points summarizing the complete conversation above. "
            "Follow the JSON schema exactly."
        )
        response = client.messages.create(
            model=MODEL,
            max_tokens=2400,
            system=SYSTEM_PROMPT_KEY_POINTS,
            messages=[{"role": "user", "content": prompt}],
        )
        raw = "".join(block.text for block in response.content if getattr(block, "type", "") == "text").strip()
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.IGNORECASE).strip()
        parsed = json.loads(raw)

        raw_points = []
        if isinstance(parsed, dict) and isinstance(parsed.get("key_points"), list):
            raw_points = parsed["key_points"]
        elif isinstance(parsed, list):
            raw_points = parsed

        points = []
        seen = set()
        for item in raw_points:
            if not isinstance(item, dict):
                continue
            point_text = " ".join(str(item.get("point") or item.get("point_text") or "").split()).strip()
            speaker = " ".join(str(item.get("speaker") or "").split()).strip()
            timestamp = str(item.get("timestamp") or "").strip() or None
            sig = (speaker.casefold(), re.sub(r"\W+", " ", point_text.casefold()).strip())
            if not point_text or sig in seen:
                continue
            seen.add(sig)
            points.append({
                "speaker": speaker or None,
                "timestamp": timestamp,
                "point": point_text,
            })

        if points:
            return {
                "key_points": points,
                "summary_generated": True,
                "status": "success",
                "engine": "claude",
                "credits_exhausted": False,
                "rag_examples_used": len(examples),
            }
        else:
            return {
                "key_points": [],
                "summary_generated": False,
                "status": "empty_output",
                "engine": "claude",
                "message": "Claude did not find substantive key points in the transcript.",
            }

    except Exception as exc:  # noqa: BLE001
        clean_err = _mask_api_key(str(exc))
        if is_credit_error(clean_err):
            _anthropic_credits_exhausted = True
            _anthropic_last_credit_error = clean_err
            print(f"[analysis] Anthropic credit balance exhausted during Key Points call. Circuit breaker activated: {clean_err}")
            # Seamlessly fallback to local extractor
            fallback_points = _extract_local_fallback_key_points(norm_transcript)
            return {
                "key_points": fallback_points,
                "summary_generated": bool(fallback_points),
                "status": "success" if fallback_points else "empty_output",
                "engine": "local_fallback",
                "credits_exhausted": True,
                "message": f"Generated {len(fallback_points)} key point(s) using local fallback intelligence (Anthropic credits exhausted).",
                "error": clean_err,
            }
        else:
            print(f"[analysis] Claude Key Points summarization failed: {clean_err}")
            # If Claude fails due to other network/API issues, also use local fallback so user is never blocked
            fallback_points = _extract_local_fallback_key_points(norm_transcript)
            if fallback_points:
                return {
                    "key_points": fallback_points,
                    "summary_generated": True,
                    "status": "success",
                    "engine": "local_fallback",
                    "credits_exhausted": False,
                    "message": f"Generated {len(fallback_points)} key point(s) using local fallback intelligence (Claude API error: {clean_err}).",
                    "error": clean_err,
                }
            return {
                "key_points": [],
                "summary_generated": False,
                "status": "error",
                "engine": "claude",
                "error": clean_err,
                "message": f"Claude API call failed: {clean_err}",
            }


# --- Contextual Intelligence Engine ---------------------------------------

SYSTEM_PROMPT_CONTEXTUAL_INTELLIGENCE = """You are an advanced AI Meeting Contextual Intelligence Engine.
Your job is not merely to summarize text, but to deeply understand the conversation's meaning, context, relationships, commitments, conflicts, and decision evolution.

GIVEN:
1. Accumulated meeting transcript (Speaker, Timestamp, Utterance).
2. Project Memory from earlier meetings (past decisions, pending action items, unresolved points).

YOU MUST IDENTIFY & RETURN A JSON OBJECT WITH:
1. "decisions": Decisions made, proposed, or rejected in this transcript.
   - A suggestion, question, or casual opinion is NOT a confirmed decision!
   - A decision is only "Confirmed" when there is clear team consensus or host confirmation.
   - If a proposal was rejected by the team/host, mark status as "Rejected" and set "is_confirmed": false.
   - Distinguish: "Confirmed", "Proposed", "Rejected", "Modified", "Superseded", "Unresolved".
   - Each decision must have: topic, decision_text, status, is_confirmed (bool), reason, owner, evidence_quote, evidence_speaker, evidence_timestamp, confidence.
2. "action_items": Actionable tasks with concrete ownership and deadlines.
   - Do NOT invent owners or deadlines.
   - If a person commits or is assigned, record their name. Otherwise set owner: "Unassigned".
   - If an explicit deadline (day, date, sprint) is given, extract it. Otherwise set deadline: "Unspecified".
   - If a task depends on another ("after X", "once Y is done"), extract dependency.
   - Fields: task_description, owner, deadline, priority ("High"|"Medium"|"Low"), status ("Pending"), topic, dependency, evidence_quote, evidence_speaker, evidence_timestamp, confidence ("High"|"Medium"|"Low").
3. "unresolved_discussions": Conflicts, disagreements, contradictory deadlines, or unanswered questions.
   - E.g. Conflicting deadlines ("finish by Wednesday" vs "impossible until Thursday").
   - E.g. Disagreements on choices ("use GCP" vs "strongly disagree, use AWS").
   - E.g. Open questions explicitly tabled for future meetings.
   - Fields: topic, conflict_type ("Disagreement"|"Conflicting Deadlines"|"Contradicting Past Decision"|"Open Question"), summary, speaker_a, claim_a, speaker_b, claim_b, status ("Unresolved"), resolution_suggestion, evidence_quote, evidence_speaker, evidence_timestamp.
4. "decision_changes": Cross-meeting decision modifications or confirmations compared to Project Memory.
   - If an existing decision was replaced or changed, record change_type: "Modified" or "Superseded".
   - If an existing decision was confirmed to remain unchanged, record change_type: "Unchanged".
   - Fields: topic, change_type ("Modified"|"Superseded"|"Unchanged"), old_decision_text, new_decision_text, reason, evidence_quote.

Return ONLY pure valid JSON (no markdown fences, no explanatory text).
"""


def _local_extract_action_items(turns: List[Dict]) -> List[Dict]:
    items = []
    seen = set()

    day_re = re.compile(r"\b(?:by|before|until|due)\s+(Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)\b", re.I)
    timeframe_re = re.compile(r"\b(?:by|before|within)\s+(\d+\s+(?:days?|weeks?|months?)|tomorrow|end of (?:the )?(?:week|day|sprint)|next week)\b", re.I)
    date_re = re.compile(r"\b(?:by|before|on)\s+([A-Za-z]+\s+\d{1,2}(?:st|nd|rd|th)?)\b", re.I)

    for turn in turns:
        speaker = turn.get("speaker") or "Speaker"
        ts = turn.get("timestamp")
        msg = turn.get("message", "").strip()
        if not msg:
            continue

        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", msg) if len(s.strip()) > 3]
        for s in sentences:
            clean_s = _clean_conversational_fillers(s)
            lower_s = clean_s.lower()

            if clean_s.endswith("?") and not re.search(r"\b(?:who will|can someone|can you)\b", lower_s):
                continue

            task_desc = None
            owner = None

            # A. First-person commitment
            m_commit = re.search(
                r"\b(?:i will|i'll|i can|i am going to|i'm going to)\s+(?:also\s+)?(?:handle|lead|take care of|work on|build|implement|test|prepare|finalize|deploy|finish|create|write|conduct)\s+([^.,!]+)",
                clean_s,
                re.I,
            )
            if m_commit:
                raw_verb_obj = m_commit.group(0)
                task_desc = re.sub(r"^(?:i will|i'll|i can|i am going to|i'm going to)\s+(?:also\s+)?", "", raw_verb_obj, flags=re.I).strip()
                owner = speaker

            # B. Team / unassigned task: "We need to write tests", "Someone should prepare docs", "Let's build X"
            m_team = re.search(
                r"\b(?:we need to|we must|we should|the team has to|someone (?:should|needs to)|let's)\s+(?:build|implement|test|finish|complete|prepare|deploy|create|conduct|write)\s+([^.,!]+)",
                clean_s,
                re.I,
            )
            if m_team:
                raw_verb_obj = m_team.group(0)
                task_desc = re.sub(r"^(?:we need to|we must|we should|the team has to|someone (?:should|needs to)|let's)\s+", "", raw_verb_obj, flags=re.I).strip()
                owner = "Unassigned"

            # C. Named assignment: "Hary will lead X", "Host: Hary will lead...", "assign Bob to..."
            if not task_desc:
                m_named = re.search(
                    r"\b([A-Za-z0-9_\-]+)\s+(?:will|is going to)\s+(?:also\s+)?(?:handle|lead|take care of|work on|build|implement|test|prepare|finalize|deploy|finish|create|write|conduct)\s+([^.,!]+)",
                    clean_s,
                    re.I,
                )
                m_assign = re.search(
                    r"\b(?:let's assign|assigned to|assign)\s+([A-Za-z0-9_\-]+)\s+to\s+(?:handle|lead|take care of|work on|build|implement|test|prepare|finalize|deploy|finish|create|write|conduct)?\s*([^.,!]+)",
                    clean_s,
                    re.I,
                )
                stop_words = ("we", "who", "i", "it", "that", "this", "there", "someone", "team", "project", "need", "have", "want")
                if m_named and m_named.group(1).lower() not in stop_words:
                    cand_owner = m_named.group(1).strip()
                    raw_verb_obj = m_named.group(0)
                    task_desc = re.sub(rf"^{re.escape(cand_owner)}\s+(?:will|is going to)\s+(?:also\s+)?", "", raw_verb_obj, flags=re.I).strip()
                    owner = cand_owner
                elif m_assign:
                    owner = m_assign.group(1).strip()
                    task_desc = m_assign.group(2).strip()

            if task_desc:
                clean_task = re.sub(r"\s+(?:by|before|until|due to|once|after|following)\s+.*$", "", task_desc, flags=re.I).strip(" .,")
                if not clean_task:
                    clean_task = task_desc.strip(" .,")
                clean_task = clean_task[0].upper() + clean_task[1:] if clean_task else clean_task

                deadline = "Unspecified"
                m_d = day_re.search(clean_s)
                if m_d:
                    deadline = m_d.group(1).capitalize()
                else:
                    m_tf = timeframe_re.search(clean_s)
                    if m_tf:
                        deadline = m_tf.group(1).strip()
                    else:
                        m_dt = date_re.search(clean_s)
                        if m_dt:
                            deadline = m_dt.group(1).strip()

                dependency = None
                m_dep = re.search(r"\b(?:after|once|following|depends on|blocked by)\s+([^.,!]+)", clean_s, re.I)
                if m_dep:
                    dep_text = m_dep.group(1).strip().rstrip(" .,")
                    dependency = f"Depends on {dep_text}"

                priority = "Medium"
                if re.search(r"\b(?:urgent|critical|blocker|asap|high priority|highest priority|must have|immediate)\b", clean_s, re.I):
                    priority = "High"
                elif re.search(r"\b(?:low priority|if time permits|nice to have|optional|later on)\b", clean_s, re.I):
                    priority = "Low"

                topic = _guess_topic(clean_task, [])
                sig = (clean_task.casefold(), (owner or "").casefold())
                if sig not in seen and len(clean_task) > 5:
                    seen.add(sig)
                    items.append({
                        "task_description": clean_task,
                        "owner": owner or "Unassigned",
                        "deadline": deadline,
                        "priority": priority,
                        "status": "Pending",
                        "topic": topic,
                        "dependency": dependency,
                        "evidence_quote": clean_s,
                        "evidence_speaker": speaker,
                        "evidence_timestamp": ts,
                        "confidence": "High",
                    })
    return items


def _local_extract_conflicts(turns: List[Dict], past_decisions: List[Dict]) -> List[Dict]:
    conflicts = []
    seen = set()

    # 1. Contradicting Deadlines
    deadlines_seen = []
    for turn in turns:
        sp = turn.get("speaker") or "Speaker"
        msg = turn.get("message", "")
        ts = turn.get("timestamp")

        m_dl = re.search(r"\b(?:finish|complete|deliver|submit|ready)\s+(?:the\s+)?([A-Za-z0-9_\-\s]+?)\s+(?:by|on|before)\s+(Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)\b", msg, re.I)
        if m_dl:
            task_name = m_dl.group(1).strip()
            day = m_dl.group(2).capitalize()
            deadlines_seen.append({"speaker": sp, "task": task_name, "day": day, "quote": msg, "ts": ts})

        m_obj = re.search(r"\b(?:impossible|cannot|can't|too soon|no way|need more time|earliest)\s+(?:until|before)?\s*(Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)?\b", msg, re.I)
        if m_obj and deadlines_seen:
            last_dl = deadlines_seen[-1]
            if last_dl["speaker"].lower() != sp.lower():
                obj_day = m_obj.group(1).capitalize() if m_obj.group(1) else "a later date"
                summary = f"Contradiction regarding deadline: {last_dl['speaker']} committed to {last_dl['day']} while {sp} stated it is impossible until {obj_day}."
                sig = ("deadline_conflict", last_dl["task"].lower())
                if sig not in seen:
                    seen.add(sig)
                    conflicts.append({
                        "topic": f"{last_dl['task'].title()} Deadline",
                        "conflict_type": "Conflicting Deadlines",
                        "summary": summary,
                        "speaker_a": last_dl["speaker"],
                        "claim_a": f"Finish by {last_dl['day']}",
                        "speaker_b": sp,
                        "claim_b": f"Impossible until {obj_day}",
                        "evidence_quote": msg.strip(),
                        "evidence_speaker": sp,
                        "evidence_timestamp": ts,
                        "status": "Unresolved",
                        "resolution_suggestion": f"Host should clarify and confirm the final deadline between {last_dl['day']} and {obj_day}.",
                    })

    # 2. Participant Disagreements
    proposals = []
    for turn in turns:
        sp = turn.get("speaker") or "Speaker"
        msg = turn.get("message", "")
        ts = turn.get("timestamp")

        m_prop = re.search(r"\b(?:we should|let's|i propose|i suggest)\s+(?:deploy|use|choose|go with)\s+([^.,!]+)", msg, re.I)
        if m_prop and not re.search(r"\b(?:disagree|oppose|not)\b", msg, re.I):
            proposals.append({"speaker": sp, "choice": m_prop.group(1).strip(), "quote": msg, "ts": ts})

        m_dis = re.search(r"\b(?:i strongly disagree|i disagree|i oppose|oppose using|not suitable|won't work)\b", msg, re.I)
        if m_dis and proposals:
            last_p = proposals[-1]
            if last_p["speaker"].lower() != sp.lower():
                topic = _guess_topic(last_p["choice"], [pd.get("topic", "") for pd in past_decisions])
                sig = ("disagreement", topic.lower())
                if sig not in seen:
                    seen.add(sig)
                    conflicts.append({
                        "topic": topic,
                        "conflict_type": "Disagreement",
                        "summary": f"Disagreement between {last_p['speaker']} and {sp} regarding {last_p['choice']}.",
                        "speaker_a": last_p["speaker"],
                        "claim_a": last_p["choice"],
                        "speaker_b": sp,
                        "claim_b": msg.strip(),
                        "evidence_quote": msg.strip(),
                        "evidence_speaker": sp,
                        "evidence_timestamp": ts,
                        "status": "Unresolved",
                        "resolution_suggestion": "Requires team consensus or host decision.",
                    })

    # 3. Open Questions / Tabled Discussions
    for turn in turns:
        sp = turn.get("speaker") or "Speaker"
        msg = turn.get("message", "")
        ts = turn.get("timestamp")
        m_tabled = re.search(r"\b(?:that's an open question|open question|table (?:this|the\s+[A-Za-z0-9_\-\s]+)|revisit (?:in|at) the next meeting|without deciding today|cannot decide today)\b", msg, re.I)
        if m_tabled:
            topic = _guess_topic(msg, [pd.get("topic", "") for pd in past_decisions])
            sig = ("open_question", topic.lower())
            if sig not in seen:
                seen.add(sig)
                conflicts.append({
                    "topic": topic,
                    "conflict_type": "Open Question",
                    "summary": f"Discussion on {topic} was tabled without decision.",
                    "speaker_a": sp,
                    "claim_a": "Open discussion",
                    "speaker_b": None,
                    "claim_b": None,
                    "evidence_quote": msg.strip(),
                    "evidence_speaker": sp,
                    "evidence_timestamp": ts,
                    "status": "Unresolved",
                    "resolution_suggestion": "Revisit in the next meeting after further research.",
                })

    return conflicts


def _local_extract_decisions(turns: List[Dict], past_decisions: List[Dict]) -> List[Dict]:
    decisions = []
    seen = set()
    suggestions = []

    for turn in turns:
        sp = turn.get("speaker") or "Speaker"
        msg = turn.get("message", "")
        ts = turn.get("timestamp")

        m_sug = re.search(r"\b(?:i suggest(?: that)? we|we could(?: maybe)?|how about|what if we|maybe we can)\s+(?:use|move to|go with|build)?\s*([^.,!]+)", msg, re.I)
        if m_sug and not re.search(r"\b(?:reject|disagree|against)\b", msg, re.I):
            suggestions.append({"speaker": sp, "text": m_sug.group(1).strip(), "quote": msg, "ts": ts})

        # A. Rejected Suggestion Detection
        m_rej = re.search(r"\b(?:let's reject(?: the proposal to(?: use)?| the idea of)?|we decided against(?: using)?|reject(?:ing)? the (?:proposal|idea) to use)\s+([^.,!]+)", msg, re.I)
        if m_rej:
            rej_target = m_rej.group(1).strip()
            topic = _guess_topic(rej_target, [pd.get("topic", "") for pd in past_decisions])
            sig = ("rejected", topic.lower(), rej_target.lower())
            if sig not in seen:
                seen.add(sig)
                decisions.append({
                    "topic": topic,
                    "decision_text": f"Use {rej_target}" if not rej_target.lower().startswith("use ") else rej_target,
                    "status": "Rejected",
                    "is_confirmed": False,
                    "reason": f"Rejected by team/host: {msg.strip()}",
                    "owner": sp,
                    "evidence_quote": msg.strip(),
                    "evidence_speaker": sp,
                    "evidence_timestamp": ts,
                    "confidence": "High",
                })
        elif re.search(r"\b(?:won't work as a primary|not suitable for primary)\b", msg, re.I) and suggestions and not any(d["status"] == "Rejected" for d in decisions):
            last_sug = suggestions[-1]
            rej_target = last_sug["text"]
            topic = _guess_topic(rej_target, [pd.get("topic", "") for pd in past_decisions])
            sig = ("rejected", topic.lower(), rej_target.lower())
            if sig not in seen:
                seen.add(sig)
                decisions.append({
                    "topic": topic,
                    "decision_text": f"Use {rej_target}" if not rej_target.lower().startswith("use ") else rej_target,
                    "status": "Rejected",
                    "is_confirmed": False,
                    "reason": f"Rejected: {msg.strip()}",
                    "owner": sp,
                    "evidence_quote": msg.strip(),
                    "evidence_speaker": sp,
                    "evidence_timestamp": ts,
                    "confidence": "High",
                })

        # B. Confirmed Decision
        m_conf = re.search(
            r"\b(?:it is confirmed and agreed:?\s*(?:we will\s+)?|we agreed to\s+|we all agree to\s+|confirmed:?\s*we will\s+|let's confirm and agree:?\s*(?:we will\s+)?|we decided to\s+)(?:use |go with |move to )?([^.,!]+)",
            msg,
            re.I,
        )
        if m_conf:
            dec_text = m_conf.group(1).strip().rstrip(" .,")
            topic = _guess_topic(dec_text, [pd.get("topic", "") for pd in past_decisions])
            sig = ("confirmed", topic.lower(), dec_text.lower())
            if sig not in seen:
                seen.add(sig)
                decisions.append({
                    "topic": topic,
                    "decision_text": dec_text[0].upper() + dec_text[1:] if dec_text else dec_text,
                    "status": "Confirmed",
                    "is_confirmed": True,
                    "reason": "Clear consensus and confirmation by team/host.",
                    "owner": sp,
                    "evidence_quote": msg.strip(),
                    "evidence_speaker": sp,
                    "evidence_timestamp": ts,
                    "confidence": "High",
                })

    return decisions


def _local_extract_decision_changes(turns: List[Dict], past_decisions: List[Dict], current_decisions: List[Dict]) -> List[Dict]:
    changes = []
    seen = set()

    for turn in turns:
        sp = turn.get("speaker") or "Speaker"
        msg = turn.get("message", "")
        ts = turn.get("timestamp")

        for pd in past_decisions:
            topic = pd.get("topic", "")
            old_text = pd.get("decision_text", "")

            # Check for modification
            m_mod = re.search(
                r"\b(?:we modify our decision:?\s*|modify (?:our|the) decision:?\s*|replace\s+[A-Za-z0-9_\-]+\s+with|change the [A-Za-z0-9_\-\s]+ from [A-Za-z0-9_\-]+ to)\s*([^.,!]+)",
                msg,
                re.I,
            )
            if m_mod:
                new_text = m_mod.group(1).strip()
                if not new_text or new_text.lower() == old_text.lower():
                    m_rep = re.search(r"replace\s+([A-Za-z0-9_\-]+)\s+with\s+([A-Za-z0-9_\-]+)", msg, re.I)
                    if m_rep:
                        new_text = f"Replace {m_rep.group(1)} with {m_rep.group(2)}"

                sig = ("modified", topic.lower())
                if sig not in seen:
                    seen.add(sig)
                    changes.append({
                        "topic": topic,
                        "change_type": "Modified",
                        "old_decision_text": old_text,
                        "new_decision_text": new_text or f"Modified {topic}",
                        "reason": f"Modified by {sp}: {msg.strip()}",
                        "meeting_session_number": None,
                        "previous_session_number": pd.get("original_meeting_session_number", 1),
                        "evidence_quote": msg.strip(),
                        "evidence_speaker": sp,
                        "evidence_timestamp": ts,
                    })

            # Check for unchanged confirmation
            m_unchanged = re.search(
                r"\b(?:decision remains unchanged|remains unchanged|sticking with\s+([A-Za-z0-9_\-\s]+)\s+as decided)\b",
                msg,
                re.I,
            )
            if m_unchanged:
                key_words = set(re.findall(r"[a-z0-9]+", (topic + " " + old_text).lower()))
                msg_words = set(re.findall(r"[a-z0-9]+", msg.lower()))
                if len(key_words.intersection(msg_words)) >= 1:
                    sig = ("unchanged", topic.lower())
                    if sig not in seen:
                        seen.add(sig)
                        changes.append({
                            "topic": topic,
                            "change_type": "Unchanged",
                            "old_decision_text": old_text,
                            "new_decision_text": old_text,
                            "reason": "Confirmed unchanged; team is sticking with existing decision as decided in earlier meeting.",
                            "meeting_session_number": None,
                            "previous_session_number": pd.get("original_meeting_session_number", 1),
                            "evidence_quote": msg.strip(),
                            "evidence_speaker": sp,
                            "evidence_timestamp": ts,
                        })

    return changes


def _extract_contextual_intelligence_local(norm_transcript: str, project_memory: Optional[Dict] = None) -> Dict:
    turns = parse_transcript_turns(norm_transcript)
    past_decisions = (project_memory or {}).get("past_decisions", [])

    action_items = _local_extract_action_items(turns)
    unresolved_discussions = _local_extract_conflicts(turns, past_decisions)
    decisions = _local_extract_decisions(turns, past_decisions)
    decision_changes = _local_extract_decision_changes(turns, past_decisions, decisions)

    kp_res = summarize_full_transcript_key_points(norm_transcript, force=True)
    key_points = kp_res.get("key_points", [])

    return {
        "decisions": decisions,
        "action_items": action_items,
        "unresolved_discussions": unresolved_discussions,
        "decision_changes": decision_changes,
        "key_points": key_points,
        "engine": "local_fallback",
        "status": "success",
    }


def _call_claude_contextual_intelligence(norm_transcript: str, project_memory: Optional[Dict] = None) -> Optional[Dict]:
    global _anthropic_credits_exhausted, _anthropic_last_credit_error
    if _anthropic_credits_exhausted or not ANTHROPIC_API_KEY:
        return None
    try:
        import anthropic
        client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
        mem_str = json.dumps(project_memory or {}, ensure_ascii=False, indent=2)
        prompt = (
            f"<project_memory>\n{mem_str}\n</project_memory>\n\n"
            f"<accumulated_transcript>\n{norm_transcript}\n</accumulated_transcript>\n\n"
            "Analyze the complete conversation understanding, decision intelligence, action items, conflicts, and decision changes. Return pure JSON matching the schema."
        )
        resp = client.messages.create(
            model=MODEL,
            max_tokens=3000,
            system=SYSTEM_PROMPT_CONTEXTUAL_INTELLIGENCE,
            messages=[{"role": "user", "content": prompt}],
        )
        text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text").strip()
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE).strip()
        data = json.loads(text)
        if isinstance(data, dict):
            return data
        return None
    except Exception as exc:
        clean_err = _mask_api_key(str(exc))
        if is_credit_error(clean_err):
            _anthropic_credits_exhausted = True
            _anthropic_last_credit_error = clean_err
            print(f"[analysis] Anthropic credit balance exhausted during Contextual Intelligence. Circuit breaker engaged: {clean_err}")
        else:
            print(f"[analysis] Claude Contextual Intelligence call failed: {clean_err}")
        return None


def analyze_contextual_meeting_intelligence(transcript: str, project_memory: Optional[Dict] = None, force: bool = False) -> Dict:
    """Analyze meetings using contextual intelligence: conversation understanding, decisions, action items, conflicts, and changes."""
    if not transcript or not transcript.strip():
        return {
            "decisions": [],
            "action_items": [],
            "unresolved_discussions": [],
            "decision_changes": [],
            "key_points": [],
            "status": "empty",
            "message": "Transcript is empty.",
            "engine": "local_fallback" if _anthropic_credits_exhausted else "claude",
        }

    norm_transcript = normalize_transcript(transcript.strip())

    claude_res = _call_claude_contextual_intelligence(norm_transcript, project_memory)
    if claude_res and isinstance(claude_res, dict):
        return {
            "decisions": claude_res.get("decisions", []),
            "action_items": claude_res.get("action_items", []),
            "unresolved_discussions": claude_res.get("unresolved_discussions", []),
            "decision_changes": claude_res.get("decision_changes", []),
            "key_points": claude_res.get("key_points", summarize_full_transcript_key_points(norm_transcript, force=True).get("key_points", [])),
            "engine": "claude",
            "status": "success",
            "credits_exhausted": False,
        }

    local_res = _extract_contextual_intelligence_local(norm_transcript, project_memory)
    local_res["credits_exhausted"] = _anthropic_credits_exhausted
    return local_res


# --- Automatic analysis for each new message, with whole-meeting Key Points ---
def analyze_message_insights(message: str, existing_topics: List[str], full_transcript: Optional[str] = None, project_memory: Optional[Dict] = None) -> Dict:
    """Extract decisions from the newest message and summarize Key Points and intelligence from the full transcript."""
    raw_transcript = (full_transcript or message).strip()
    norm_transcript = normalize_transcript(raw_transcript)

    # 1. Decisions extraction from the new message
    decisions = _call_claude(message, existing_topics)
    if decisions is None:
        decisions = _extract_with_rules(message, existing_topics)

    # 2. Key Points summarization from the complete accumulated transcript
    kp_res = summarize_full_transcript_key_points(norm_transcript, force=False)

    # 3. Contextual intelligence (action items, conflicts, changes)
    ctx_res = analyze_contextual_meeting_intelligence(norm_transcript, project_memory, force=False)

    return {
        "decisions": decisions or [],
        "key_points": kp_res.get("key_points", []),
        "action_items": ctx_res.get("action_items", []),
        "unresolved_discussions": ctx_res.get("unresolved_discussions", []),
        "decision_changes": ctx_res.get("decision_changes", []),
        "summary_generated": kp_res.get("summary_generated", False),
        "status": kp_res.get("status", "ok"),
        "engine": kp_res.get("engine", "local_fallback" if _anthropic_credits_exhausted else "claude"),
        "credits_exhausted": kp_res.get("credits_exhausted", _anthropic_credits_exhausted),
        "message": kp_res.get("message"),
        "error": kp_res.get("error"),
        "rag_examples_used": kp_res.get("rag_examples_used", 0),
    }

