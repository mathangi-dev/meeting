# --- Automatic analysis for each newly sent meeting message -----------------
def analyze_message_insights(message: str, existing_topics: List[str]) -> Dict:
    """Return decisions and important key points for one new speaker message."""
    system_prompt = """You analyze one new message from a team meeting. Extract only information explicitly supported by the message.
Return ONLY valid JSON with this shape:
{"decisions": [{"topic": string, "decision_text": string, "reason": string|null, "issue": string|null, "owner": string|null, "evidence_quote": string, "evidence_speaker": string|null, "evidence_timestamp": string|null}], "key_points": [{"point_text": string, "evidence_quote": string}]}
A decision is a clear choice or agreement. A key point is a useful task, deadline, concern, requirement, plan, risk, update, or important fact that is not already a decision. Do not invent names, dates, owners, or commitments. If neither exists, return empty arrays. Reuse an existing topic when relevant.
"""
    if ANTHROPIC_API_KEY:
        try:
            import anthropic
            client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
            prompt = f"Known decision topics: {existing_topics if existing_topics else 'none'}\nNew message:\n{message}"
            response = client.messages.create(
                model=MODEL,
                max_tokens=1400,
                system=system_prompt,
                messages=[{"role": "user", "content": prompt}],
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
