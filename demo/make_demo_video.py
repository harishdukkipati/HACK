"""Lay the voiceover clips over the screen recording at their timestamps.

  python demo/make_demo_video.py <screen-recording.mov>

Clips are demo/voiceover/1.mp3 ... 12.mp3, one per narration paragraph in
docs/VOICEOVER_PLAIN.txt. A clip longer than its slot is sped up slightly (max
15%); if it still overruns, the next clip starts right after it instead.
"""

import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
CLIPS = HERE / "voiceover"
OUT = HERE / "PayPilot_demo.mp4"
SLOTS = [0, 9, 21, 30, 42, 59, 78, 90, 104, 126, 144, 162]  # start second of each narration block
MAX_TEMPO = 1.15
GAP = 0.25


def duration(path) -> float:
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)]
    )
    return float(out)


def main(video: str) -> None:
    video_len = duration(video)
    ends = SLOTS[1:] + [video_len]
    inputs, filters, prev_end = [], [], 0.0
    for i, (start, end) in enumerate(zip(SLOTS, ends)):
        clip = CLIPS / f"{i + 1}.mp3"
        d = duration(clip)
        begin = max(start + 0.2, prev_end + GAP)
        room = end - begin - 0.2
        tempo = min(MAX_TEMPO, max(1.0, d / room)) if room > 0 else MAX_TEMPO
        length = d / tempo
        prev_end = begin + length
        ms = int(begin * 1000)
        inputs += ["-i", str(clip)]
        filters.append(f"[{i + 1}:a]atempo={tempo:.3f},adelay={ms}|{ms}[a{i}]")
        print(f"clip {i + 1:>2}: {d:4.1f}s x{tempo:.2f} -> {begin:6.1f}s to {prev_end:6.1f}s (slot {start}-{end:.0f})")
    mix = "".join(f"[a{i}]" for i in range(len(SLOTS)))
    graph = (
        ";".join(filters)
        + f";{mix}amix=inputs={len(SLOTS)}:normalize=0,apad=whole_dur={video_len:.3f},atrim=0:{video_len:.3f}[aout]"
        + ";[0:v]scale=1920:-2,format=yuv420p[vout]"  # 1080p H.264 keeps the file small enough for GitHub
    )
    cmd = [
        "ffmpeg", "-y", "-v", "error", "-i", video, *inputs,
        "-filter_complex", graph, "-map", "[vout]", "-map", "[aout]",
        "-c:v", "libx264", "-preset", "medium", "-crf", "23",
        "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(OUT),
    ]
    subprocess.run(cmd, check=True)
    print(f"wrote {OUT} ({duration(OUT):.1f}s, {OUT.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main(sys.argv[1])
