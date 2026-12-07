"""Generate speech with ElevenLabs. The SDK reads ELEVENLABS_API_KEY from the environment."""

import argparse
import os
from pathlib import Path

from elevenlabs import ElevenLabs

ROOT = Path(__file__).resolve().parent
ENV_PATH = ROOT / ".env.local"
DEFAULT_VOICE_ID = "tnSpp4vdxKPjI9w0GnoV"


def load_env_file(path: Path) -> None:
    if not path.is_file():
        raise SystemExit(f"Missing {path.name}. Run ElevenLabs onboard from the project root.")
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if key.startswith("export "):
            key = key[len("export ") :].strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate speech with ElevenLabs.")
    parser.add_argument("text", help="Text to speak")
    parser.add_argument("--voice-id", default=DEFAULT_VOICE_ID)
    parser.add_argument("--output", default="output.mp3")
    args = parser.parse_args()

    load_env_file(ENV_PATH)
    client = ElevenLabs()
    audio = client.text_to_speech.convert(
        text=args.text,
        voice_id=args.voice_id,
        model_id="eleven_v4",
    )
    output = Path(args.output)
    with output.open("wb") as handle:
        for chunk in audio:
            handle.write(chunk)
    print(f"Wrote {output}")


if __name__ == "__main__":
    main()
