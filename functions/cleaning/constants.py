"""Limits for room cleaning submissions (kept in step with CLEANING_LIMITS in the web app and storage.rules)."""

import re

MIN_VIDEO_SECONDS = 30
MAX_VIDEO_SECONDS = 120
MAX_VIDEO_BYTES = 50 * 1024 * 1024
MAX_NOTE_CHARS = 300

# crypto.randomUUID() in the browser: names both the video file and the record.
VIDEO_ID_RE = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")
