"""Director: every voice line in sync with its own shot, and AI clips that really move.

* the placement rule shared by mix_audio.py, the storyboard and the sync gate (after the shot starts and after the
  transition into it), and shots lengthened to fit their line (unless the length is locked);
* sync_check.py, the export gate: overlaps, a line crossing into the next shot or past the end, captions drifting;
* captions that follow the measured voice lines (transcribe.cues_by_spans);
* motion_check.py: subject motion with the camera move taken out (a Ken Burns move on a still scores low).
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from mewlith import director, director_storyboard as sb, sandbox

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "mewlith" / "skills_bundled" / director.SKILL / "scripts"
sys.path.insert(0, str(SCRIPTS))
import mix_audio  # noqa: E402
import motion_check  # noqa: E402
import transcribe  # noqa: E402

HAVE_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
needs_ffmpeg = pytest.mark.skipif(not HAVE_FFMPEG, reason="ffmpeg/ffprobe not installed on this runner")


def _ff(*args: str) -> None:
    subprocess.run(["ffmpeg", "-y", "-v", "error", *args], check=True)


def _line(path: Path, lead: float, speech: float, tail: float = 0.3) -> None:
    """A voice file: `lead` s of silence, `speech` s of tone, `tail` s of silence."""
    path.parent.mkdir(parents=True, exist_ok=True)
    _ff("-f", "lavfi", "-i", f"anullsrc=r=24000:cl=mono:d={lead}", "-f", "lavfi", "-i", f"sine=f=220:r=24000:d={speech}",
        "-f", "lavfi", "-i", f"anullsrc=r=24000:cl=mono:d={tail}", "-filter_complex", "[0][1][2]concat=n=3:v=0:a=1",
        "-c:a", "pcm_s16le", str(path))


# -- the shared placement rule --------------------------------------------------------------------------
@pytest.mark.parametrize("incoming, lead", [(0.0, 0.15), (0.3, 0.35), (0.5, 0.55), (0.05, 0.15)])
def test_a_line_starts_after_its_shot_and_after_the_transition_into_it(incoming, lead):
    assert mix_audio.vo_lead(incoming) == sb._vo_lead(incoming) == lead


def test_shots_grow_to_fit_their_line_unless_locked():
    shots = [{"shot_id": "A", "duration_s": 3, "transition_out": {"type": "dissolve", "duration_s": 0.3}},
             {"shot_id": "B", "duration_s": 3, "transition_out": {"type": "cut", "duration_s": 0}},
             {"shot_id": "C", "duration_s": 3}, {"shot_id": "D", "duration_s": 5}]
    plan = {r["shot_id"]: r for r in sb._fit_plan(shots, {"A": 4.0, "B": 2.0, "C": 3.5, "D": 2.0}, {"C"})}
    assert plan["A"]["extended_to"] == 4.6  # 0.15 lead + 4.0 speech + 0.15 tail + 0.3 dissolve out
    assert plan["B"]["need_s"] == 2.5 and plan["B"]["fits"] and "extended_to" not in plan["B"]  # 0.35 after the dissolve
    assert plan["C"]["fits"] is False and plan["C"]["locked"]  # locked: reported, never changed
    assert plan["D"]["fits"] and "extended_to" not in plan["D"]  # never shrinks
    big = sb._fit_plan([{"shot_id": "A", "duration_s": 3}], {"A": 40.0}, set())
    assert big[0]["fits"] is False  # over the 30 s cap


# -- the sync gate ----------------------------------------------------------------------------------------
def _project(tmp: Path, durs: list[float], speech: list[float], tr: float = 0.3) -> tuple[Path, Path, Path]:
    shots, tl, t = [], [], 0.0
    for i, (d, s) in enumerate(zip(durs, speech)):
        sid = f"S01-0{i + 1}"
        out = tr if i + 1 < len(durs) else 0.0
        shots.append({"shot_id": sid, "duration_s": d, "vo": f"line {i}", "transition_out": {"type": "dissolve", "duration_s": out}})
        tl.append({"shot_id": sid, "start": round(t, 3), "end": round(t + d, 3), "transition_out": {"type": "dissolve", "duration_s": out}})
        t += d - out
        _line(tmp / "audio" / f"{sid}_vo.wav", 0.05, s)
    sl = tmp / "shotlist.json"
    sl.write_text(json.dumps({"title": "T", "aspect": "16:9", "fps": 24, "scenes": [{"scene_id": "S01", "shots": shots}]}), encoding="utf-8")
    tlp = tmp / "timeline.json"
    tlp.write_text(json.dumps(tl), encoding="utf-8")
    return sl, tlp, tmp / "audio"


def _gate(sl: Path, tl: Path, audio: Path, *extra: str) -> tuple[int, dict]:
    r = subprocess.run([sys.executable, str(SCRIPTS / "sync_check.py"), "--timeline", str(tl), "--shotlist", str(sl),
                        "--audio-dir", str(audio), *extra], capture_output=True, text=True, timeout=120)
    return r.returncode, json.loads(r.stdout)


@needs_ffmpeg
def test_the_gate_passes_fitted_shots_and_reports_each_line(tmp_path):
    speech = [3.0, 2.5, 2.0]
    shots = [{"shot_id": f"S01-0{i + 1}", "duration_s": 2.0, "transition_out": {"type": "dissolve", "duration_s": 0.3 if i < 2 else 0}}
             for i in range(3)]
    plan = sb._fit_plan(shots, {f"S01-0{i + 1}": 0.05 + s for i, s in enumerate(speech)}, set())
    durs = [r.get("extended_to", r["duration_s"]) for r in plan]
    sl, tl, audio = _project(tmp_path, durs, speech)
    code, rep = _gate(sl, tl, audio)
    assert code == 0 and rep["ok"] and rep["overlaps"] == 0, rep["problems"]
    for row in rep["shots"]:
        assert row["clean_start"] <= row["speech_start"] < row["speech_end"] <= row["clean_end"]
    assert all(r["gap_to_next"] >= 0.3 for r in rep["shots"][:-1])


@needs_ffmpeg
def test_the_gate_catches_overlaps_lines_crossing_into_the_next_shot_and_past_the_end(tmp_path):
    sl, tl, audio = _project(tmp_path, [3.0, 3.0, 3.0], [4.0, 3.2, 3.5])  # the old sample: 3 s shots, longer lines
    code, rep = _gate(sl, tl, audio)
    assert code == 3 and not rep["ok"] and rep["overlaps"] >= 1
    text = "\n".join(rep["problems"])
    assert "overlap" in text and "past its shot" in text and "past the end of the video" in text


@needs_ffmpeg
def test_the_gate_checks_caption_drift_and_cues_spanning_two_lines(tmp_path):
    sl, tl, audio = _project(tmp_path, [3.0, 3.0], [2.0, 2.0])
    rep0 = _gate(sl, tl, audio)[1]
    s1, s2 = (r["speech_start"] for r in rep0["shots"])
    srt = tmp_path / "c.srt"

    def ts(x: float) -> str:
        return f"00:00:{int(x):02d},{int(round((x % 1) * 1000)):03d}"
    srt.write_text(f"1\n{ts(s1 + 0.05)} --> {ts(s1 + 1.0)}\nhello\n\n2\n{ts(s2 + 0.3)} --> {ts(s2 + 1.5)}\nlate\n", encoding="utf-8")
    code, rep = _gate(sl, tl, audio, "--srt", str(srt))
    assert code == 3 and rep["max_caption_drift_s"] == pytest.approx(0.3, abs=0.01)
    assert any("300 ms after the voice" in p for p in rep["problems"])
    srt.write_text(f"1\n{ts(s1)} --> {ts(s2 + 1.0)}\nall of it\n", encoding="utf-8")
    assert any("spans the break" in p for p in _gate(sl, tl, audio, "--srt", str(srt))[1]["problems"])


def test_captions_follow_the_voice_lines_and_never_cross_from_one_to_the_next():
    words = [{"start": 0.20, "end": 0.5, "word": " Hello"}, {"start": 0.55, "end": 1.0, "word": " there."},
             {"start": 1.05, "end": 1.3, "word": " Next"}, {"start": 1.35, "end": 1.9, "word": " line."}]
    cues = transcribe.cues_by_spans(words, [[0.15, 1.02], [1.32, 2.0]])
    assert cues[0]["start"] == pytest.approx(0.15) and "Hello" in cues[0]["text"]
    line2 = [c for c in cues if "line." in c["text"]]
    assert line2 and line2[0]["start"] >= 1.0 and all(c["end"] <= 1.32 for c in cues if "there." in c["text"])
    assert not any("there." in c["text"] and "line." in c["text"] for c in cues)


# -- the motion check ----------------------------------------------------------------------------------
@needs_ffmpeg
def test_motion_check_tells_a_moving_subject_from_a_frozen_or_ken_burns_clip(tmp_path):
    still, moving, kb = tmp_path / "still.mp4", tmp_path / "moving.mp4", tmp_path / "kb.mp4"
    _ff("-f", "lavfi", "-i", "color=c=gray:s=320x180:r=24:d=3", "-pix_fmt", "yuv420p", str(still))
    _ff("-f", "lavfi", "-i", "testsrc2=s=320x180:r=24:d=3", "-pix_fmt", "yuv420p", str(moving))
    pic = tmp_path / "pic.png"
    _ff("-f", "lavfi", "-i", "mandelbrot=s=640x360", "-frames:v", "1", str(pic))
    _ff("-loop", "1", "-i", str(pic), "-vf", "zoompan=z='1+0.12*on/72':d=1:s=320x180:fps=24,format=yuv420p", "-frames:v", "72", str(kb))
    s, m, k = (motion_check.score(str(p))["score"] for p in (still, moving, kb))
    assert s < 1 and k < motion_check.THRESHOLD <= m, (s, m, k)
    r = subprocess.run([sys.executable, str(SCRIPTS / "motion_check.py"), str(still), "--json"], capture_output=True, text=True)
    assert r.returncode == 3 and json.loads(r.stdout)["low_motion"] is True
    ws = sandbox.default_root()
    ws.mkdir(parents=True, exist_ok=True)
    shutil.copy(moving, ws / "moving.mp4")
    assert director.motion_check("moving.mp4")["low_motion"] is False


def test_captions_show_each_lines_own_script_words_in_its_own_language():
    # Whisper heard the French line as English and the Arabic one as a translation: the captions keep the script
    heard = [{"start": 0.3, "end": 0.6, "word": " Check"}, {"start": 0.65, "end": 1.0, "word": " Blanc"},
             {"start": 1.1, "end": 1.9, "word": " manufactured"}, {"start": 2.6, "end": 3.0, "word": " Welcome"},
             {"start": 3.05, "end": 3.9, "word": " studio"}]
    spans = [{"start": 0.25, "end": 2.0, "text": "Chaque plan est fabriqué sur votre propre ordinateur.", "lang": "fr-FR"},
             {"start": 2.5, "end": 4.0, "text": "مرحبا بكم في ميوليث، استوديو الفيديو على جهازك.", "lang": "ar"}]
    cues = transcribe.cues_by_spans(heard, spans, "en")
    text = " ".join(c["text"].replace("\n", " ") for c in cues)
    assert "fabriqué" in text and "ميوليث" in text and "Blanc" not in text and "Welcome" not in text
    assert cues[0]["start"] == 0.25 and all(c["end"] <= 2.44 for c in cues if "ordinateur" in c["text"] or "plan" in c["text"])
    assert [c for c in cues if "ميوليث" in c["text"]][0]["start"] >= 2.5
    assert all(c["end"] <= 4.0 + 1e-9 for c in cues)
    # the old [start, end] form still works
    assert transcribe.cues_by_spans(heard[:3], [[0.25, 2.0]])[0]["start"] == 0.25
