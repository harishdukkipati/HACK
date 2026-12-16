"""Lay the voiceover clips over the screen recording, synced to on-screen actions.

  python demo/make_demo_video.py <screen-recording.mov>

Clips are demo/voiceover/1.mp3 ... 12.mp3, one per paragraph of
docs/VOICEOVER_PLAIN.txt. Each clip starts on the action it describes (times
below were read off the recording frame by frame). Dead time is cut, and the
last frame is held so the closing line does not run past the recording.
"""

import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
CLIPS = HERE / "voiceover"
OUT = HERE / "PayPilot_demo.mp4"

# Parts of the recording to keep (seconds). 133-142 is an empty screen.
KEEP = [(0.0, 133.0), (142.0, 167.5)]
HOLD_END = 3.0  # freeze the final frame this long

# (clip number, start in the ORIGINAL recording, what is on screen then)
CUES = [
    (1, 0.2, "intro card"),
    (2, 10.0, "app opens; typing the first message"),
    (3, 22.0, "message sent; refund lands at 25s, answer at 27s"),
    (4, 38.0, "New session clicked"),
    (5, 47.0, "same complaint sent; 'already sorted' answer at 54s"),
    (6, 67.0, "push-back sent; answer at 73s"),
    (7, 80.0, "typing the $500 request; refused at 87s"),
    (8, 90.0, "ON HOLD at 89s; answer at 92s"),
    (9, 113.5, "Marcus asks for $600 at 116s; approved at 121s"),
    (10, 130.5, "new session for Marcus"),
    (11, 151.0, "'what happened to my $600' sent; answer at 158s"),
    (12, 163.0, "closing line over the final answer"),
]
MAX_TEMPO = 1.12
GAP = 0.15


def duration(path) -> float:
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)]
    )
    return float(out)


def to_output_time(t: float) -> float:
    """Map a time in the original recording to the edited (cut) timeline."""
    out = 0.0
    for a, b in KEEP:
        if t < a:
            return out
        if t <= b:
            return out + (t - a)
        out += b - a
    return out


def main(video: str) -> None:
    total = sum(b - a for a, b in KEEP) + HOLD_END
    starts = [to_output_time(t) for _, t, _ in CUES]
    inputs, filters, prev_end = [], [], 0.0
    for i, (n, _, what) in enumerate(CUES):
        clip = CLIPS / f"{n}.mp3"
        d = duration(clip)
        begin = max(starts[i], prev_end + GAP)
        limit = (starts[i + 1] if i + 1 < len(CUES) else total) - 0.1
        tempo = min(MAX_TEMPO, max(1.0, d / max(limit - begin, 0.1)))
        prev_end = begin + d / tempo
        ms = int(begin * 1000)
        inputs += ["-i", str(clip)]
        filters.append(f"[{i + 1}:a]atempo={tempo:.3f},adelay={ms}|{ms}[a{i}]")
        print(f"clip {n:>2} x{tempo:.2f}  {begin:6.1f}s -> {prev_end:6.1f}s   {what}")

    cuts = "".join(
        f"[0:v]trim={a}:{b},setpts=PTS-STARTPTS[v{k}];" for k, (a, b) in enumerate(KEEP)
    )
    joined = "".join(f"[v{k}]" for k in range(len(KEEP)))
    mix = "".join(f"[a{i}]" for i in range(len(CUES)))
    graph = (
        cuts
        + f"{joined}concat=n={len(KEEP)}:v=1:a=0,tpad=stop_mode=clone:stop_duration={HOLD_END},"
        + "scale=1920:-2,format=yuv420p[vout];"  # 1080p H.264 keeps the file small enough for GitHub
        + ";".join(filters)
        + f";{mix}amix=inputs={len(CUES)}:normalize=0,apad=whole_dur={total:.3f},atrim=0:{total:.3f}[aout]"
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
