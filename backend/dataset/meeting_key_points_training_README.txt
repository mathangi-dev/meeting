Meeting Key Points Extraction Dataset
======================================

File: meeting_key_points_training.jsonl
Examples: 15

Each line is one JSON training example:
- input: ordered messages with username, timestamp, and message
- output.key_points: concise extracted points with speaker and timestamp

Training target:
Convert each meeting message into a concise, faithful summary. Keep the speaker and
timestamp. Capture proposals, decisions, responsibilities, deadlines, risks, requirements,
and unresolved questions. Do not treat suggestions as confirmed decisions. Do not invent
facts. Greetings and filler can be omitted when they add no useful information.

The dataset is a starter set. Review outputs and add more examples from your own meetings
before production use. Fine-tuning format varies by model provider; convert this JSONL
to the provider's required schema if needed. If your app uses a normal LLM API, first try
a strong prompt with a few examples before fine-tuning.
