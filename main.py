import os
import json
import subprocess
import tempfile
import uuid
import re
from flask import Flask, request, jsonify
from flask_cors import CORS
from youtube_transcript_api import YouTubeTranscriptApi
from youtube_transcript_api._errors import TranscriptsDisabled, NoTranscriptFound

app = Flask(__name__)
CORS(app)


def fetch_transcript_with_api(video_id: str, lang: str = "en"):
    """Fetch transcript using youtube-transcript-api"""
    try:
        # Try multiple language codes
        lang_codes = [lang]
        if lang == "en":
            lang_codes = ["en", "en-US", "en-GB"]
        elif lang == "ja":
            lang_codes = ["ja", "ja-JP"]

        transcript_list = YouTubeTranscriptApi.list_transcripts(video_id)

        transcript = None

        # Try to find any available transcript
        for t in transcript_list:
            transcript = t
            break

        if not transcript:
            # Try direct fetch as fallback
            data = YouTubeTranscriptApi.get_transcript(video_id, languages=lang_codes)
            return [
                {
                    "text": item["text"],
                    "offset": int(item["start"] * 1000),
                    "duration": int(item["duration"] * 1000)
                }
                for item in data
            ]

        data = transcript.fetch()

        return [
            {
                "text": item["text"],
                "offset": int(item["start"] * 1000),
                "duration": int(item["duration"] * 1000)
            }
            for item in data
        ]
    except Exception as e:
        raise Exception(f"youtube-transcript-api error: {str(e)}")


def fetch_transcript_with_ytdlp(video_id: str, lang: str = "en"):
    """Fetch transcript using yt-dlp as fallback"""

    with tempfile.TemporaryDirectory() as tmpdir:
        file_id = str(uuid.uuid4())
        output_path = os.path.join(tmpdir, f"transcript_{file_id}")

        cmd = [
            "yt-dlp",
            "--write-auto-sub",
            "--sub-lang", lang,
            "--sub-format", "json3",
            "--skip-download",
            "-o", output_path,
            f"https://www.youtube.com/watch?v={video_id}"
        ]

        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=60
        )

        if result.returncode != 0:
            raise Exception(f"yt-dlp error: {result.stderr}")

        # Find the subtitle file
        subtitle_path = f"{output_path}.{lang}.json3"

        if not os.path.exists(subtitle_path):
            for f in os.listdir(tmpdir):
                if f.endswith(".json3"):
                    subtitle_path = os.path.join(tmpdir, f)
                    break
            else:
                raise Exception("No subtitle file found")

        with open(subtitle_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        items = []
        events = data.get("events", [])

        for event in events:
            segs = event.get("segs", [])
            if not segs:
                continue

            text = "".join(seg.get("utf8", "") for seg in segs)
            text = text.replace("\n", " ").strip()

            if text:
                items.append({
                    "text": text,
                    "offset": event.get("tStartMs", 0),
                    "duration": event.get("dDurationMs", 0)
                })

        return items


def fetch_transcript(video_id: str, lang: str = "en"):
    """Fetch transcript - try youtube-transcript-api first, then yt-dlp"""

    # Validate video_id
    if not re.match(r'^[a-zA-Z0-9_-]{11}$', video_id):
        raise ValueError("Invalid video ID format")

    # Try youtube-transcript-api first (more reliable for cloud)
    try:
        return fetch_transcript_with_api(video_id, lang)
    except Exception as api_error:
        print(f"youtube-transcript-api failed: {api_error}")

        # Fallback to yt-dlp
        try:
            return fetch_transcript_with_ytdlp(video_id, lang)
        except Exception as ytdlp_error:
            print(f"yt-dlp also failed: {ytdlp_error}")
            raise Exception(f"All methods failed. API: {api_error}, yt-dlp: {ytdlp_error}")


@app.route("/transcript", methods=["GET"])
def get_transcript():
    video_id = request.args.get("videoId")
    lang = request.args.get("lang", "en")

    if not video_id:
        return jsonify({"error": "videoId is required"}), 400

    try:
        transcript = fetch_transcript(video_id, lang)
        return jsonify(transcript)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "ok"})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port)
