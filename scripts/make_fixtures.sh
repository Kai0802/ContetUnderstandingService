#!/usr/bin/env bash
# Generate synthetic test clips with ffmpeg. Solid-colour segments concatenated
# to known durations, so the expected shot boundaries are known exactly and a
# detector regression is visible without hand-labelling real ads.
set -euo pipefail

OUT="$(cd "$(dirname "$0")/.." && pwd)/tests/fixtures"
mkdir -p "$OUT"

SIZE=270x480
RATE=30

# varied_shots: 4 shots at 1.0 / 3.5 / 1.2 / 4.0 s -> high length variation.
# The red -> green cut is load-bearing: ffmpeg's "green" is (0,128,0), whose
# luma is within one point of red's, so a luma-only detector scores that cut at
# roughly zero and reports 3 shots instead of 4. Keep these colours.
ffmpeg -v error -y \
  -f lavfi -i "color=c=red:s=$SIZE:r=$RATE:d=1.0" \
  -f lavfi -i "color=c=green:s=$SIZE:r=$RATE:d=3.5" \
  -f lavfi -i "color=c=blue:s=$SIZE:r=$RATE:d=1.2" \
  -f lavfi -i "color=c=white:s=$SIZE:r=$RATE:d=4.0" \
  -filter_complex "[0:v][1:v][2:v][3:v]concat=n=4:v=1:a=0[v]" \
  -map "[v]" -pix_fmt yuv420p "$OUT/varied_shots.mp4"

# uniform_shots: 4 shots at 2.0 s each -> zero length variation.
ffmpeg -v error -y \
  -f lavfi -i "color=c=red:s=$SIZE:r=$RATE:d=2.0" \
  -f lavfi -i "color=c=green:s=$SIZE:r=$RATE:d=2.0" \
  -f lavfi -i "color=c=blue:s=$SIZE:r=$RATE:d=2.0" \
  -f lavfi -i "color=c=white:s=$SIZE:r=$RATE:d=2.0" \
  -filter_complex "[0:v][1:v][2:v][3:v]concat=n=4:v=1:a=0[v]" \
  -map "[v]" -pix_fmt yuv420p "$OUT/uniform_shots.mp4"

# single_shot: one continuous 5 s shot -> below R5's min_shots gate.
ffmpeg -v error -y \
  -f lavfi -i "color=c=red:s=$SIZE:r=$RATE:d=5.0" \
  -pix_fmt yuv420p "$OUT/single_shot.mp4"

echo "fixtures written to $OUT"
ls -1 "$OUT"
