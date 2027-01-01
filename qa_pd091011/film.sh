#!/bin/bash
# PD-10/11 film: a private Xvfb, x11grab with the real cursor, and the driver.
# Needs Xvfb and ffmpeg. PYTHON, QA_OUT and DISPLAY_NO can be set from outside.
set -u
REPO="$(cd "$(dirname "$0")/.." && pwd)"
export QA_OUT="${QA_OUT:-${TMPDIR:-/tmp}/puck-dynasty-qa}"
OUT="$QA_OUT/pd091011"; mkdir -p "$OUT"
NO="${DISPLAY_NO:-98}"
if [ -e "/tmp/.X$NO-lock" ]; then
  echo "display :$NO is in use; set DISPLAY_NO to a free one" >&2; exit 2
fi
Xvfb ":$NO" -screen 0 1600x1000x24 > "$OUT/xvfb.log" 2>&1 &
XVFB=$!
trap 'kill "$XVFB" 2>/dev/null' EXIT
sleep 1
ffmpeg -y -loglevel error -f x11grab -draw_mouse 1 -framerate 15 \
  -video_size 1600x1000 -i ":$NO" -c:v libx264 -preset veryfast -crf 23 \
  -pix_fmt yuv420p "$OUT/raw.mp4" > "$OUT/ffmpeg.log" 2>&1 &
FF=$!
sleep 1
cd "$REPO" || exit 1
DISPLAY=":$NO" QT_QPA_PLATFORM=xcb timeout 420 "${PYTHON:-python3}" \
  qa_pd091011/film_driver.py > "$OUT/driver_stdout.log" 2>&1
RC=$?
echo "driver exit=$RC"
sleep 1
kill -INT "$FF" 2>/dev/null; wait "$FF" 2>/dev/null
ffprobe -v error -show_entries format=duration -of csv=p=0 "$OUT/raw.mp4"
ls -lh "$OUT/raw.mp4"; cat "$OUT/verdict.json" 2>/dev/null; tail -30 "$OUT/log.txt"
exit "$RC"
