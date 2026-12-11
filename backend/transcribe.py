"""
Optional Whisper speech-to-text hook.

Not required for the 50% prototype demo (which uses text transcripts
directly). Wire this in later for real audio upload:

    pip install openai-whisper   # needs ffmpeg installed on the system
    from transcribe import transcribe_audio
    text = transcribe_audio("meeting1.mp3")

Left as a separate, optional module so the core demo has no heavy
dependency on Whisper/ffmpeg being installed.
"""


def transcribe_audio(file_path: str, model_size: str = "base") -> str:
    import whisper  # local import: only required if this function is used

    model = whisper.load_model(model_size)
    result = model.transcribe(file_path)
    return result["text"]
