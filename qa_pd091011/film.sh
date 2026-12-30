#!/bin/bash
# PD-10/11 lane A film: Xvfb :98 + x11grab real cursor + driver.
set -u
OUT=/tmp/pd091011; mkdir -p "$OUT"
pkill -f "Xvfb :98" 2>/dev/null; sleep 0.5
Xvfb :98 -screen 0 1600x1000x24 > "$OUT/xvfb.log" 2>&1 &
XVFB=$!
sleep 1
ffmpeg -y -loglevel error -f x11grab -draw_mouse 1 -framerate 15 \
  -video_size 1600x1000 -i :98 -c:v libx264 -preset veryfast -crf 23 \
  -pix_fmt yuv420p "$OUT/raw.mp4" > "$OUT/ffmpeg.log" 2>&1 &
FF=$!
sleep 1
cd ~/workspace/HOCKEY-MANAGER-native-ui
DISPLAY=:98 QT_QPA_PLATFORM=xcb \
  LD_LIBRARY_PATH="$HOME/workspace/pd-footage/libs/usr/lib/x86_64-linux-gnu" \
  timeout 420 ~/workspace/.pdvenv/bin/python qa_pd091011/film_driver.py \
  > "$OUT/driver_stdout.log" 2>&1
echo "driver exit=$?"
sleep 1
kill -INT $FF 2>/dev/null; wait $FF 2>/dev/null
kill $XVFB 2>/dev/null
ffprobe -v error -show_entries format=duration -of csv=p=0 "$OUT/raw.mp4"
ls -lh "$OUT/raw.mp4"; cat "$OUT/verdict.json" 2>/dev/null; tail -30 "$OUT/log.txt"
