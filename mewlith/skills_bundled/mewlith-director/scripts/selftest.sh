#!/usr/bin/env bash
# Self-test of every helper with synthetic media only (ffmpeg testsrc2 / sine / noise). No GPU, no models, no network.
# Usage: bash scripts/selftest.sh [workdir]      Exit 0 = all passed.   Needs: ffmpeg, ffprobe, python3, numpy, Pillow.
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT="$(dirname "$HERE")"
W="${1:-$(mktemp -d /tmp/director_selftest.XXXXXX)}"; mkdir -p "$W"; cd "$W" || exit 2
PASS=0; FAIL=0
ok()   { echo "PASS  $1"; PASS=$((PASS+1)); }
bad()  { echo "FAIL  $1"; FAIL=$((FAIL+1)); }
t()    { local name="$1"; shift; if "$@" >"log_$name.txt" 2>&1; then ok "$name"; else bad "$name (see $W/log_$name.txt)"; fi; }
tx()   { local name="$1" want="$2"; shift 2; "$@" >"log_$name.txt" 2>&1; local rc=$?; if [ "$rc" = "$want" ]; then ok "$name (exit $rc as expected)"; else bad "$name (exit $rc, wanted $want)"; fi; }
SL="$ROOT/templates/example_shotlist.json"; SB="$ROOT/templates/example_style_bible.json"
P="python3 $HERE"

# --- synthetic media
mkdir -p clips audio/music
ffmpeg -y -v error -f lavfi -i "testsrc2=s=720x1280:r=24:d=5" -f lavfi -i "sine=f=440:d=5" -c:v libx264 -pix_fmt yuv420p -c:a aac -shortest clips/S01-01.mp4
ffmpeg -y -v error -f lavfi -i "testsrc2=s=640x360:r=25:d=5,hue=h=60" -c:v libx264 -pix_fmt yuv420p clips/S01-02.mp4
ffmpeg -y -v error -f lavfi -i "gradients=s=1024x1024:d=1" -frames:v 1 clips/S02-01.png
for s in S01-01:220:4 S01-02:330:5 S02-01:440:4; do IFS=: read id f d <<<"$s"; ffmpeg -y -v error -f lavfi -i "sine=f=$f:d=$d" -af volume=0.4 audio/${id}_vo.wav; done
ffmpeg -y -v error -f lavfi -i "anoisesrc=d=0.6:c=pink:a=0.5" audio/S01-01_sfx1.wav
ffmpeg -y -v error -f lavfi -i "anoisesrc=d=0.6:c=white:a=0.3" audio/S01-02_sfx1.wav
ffmpeg -y -v error -f lavfi -i "sine=f=110:d=6" -af volume=0.5 audio/music/M1.wav

# --- validate_shotlist
t validate_ok $P/validate_shotlist.py "$SL" --style-bible "$SB"
python3 - "$SL" <<'EOF2'
import json,sys,copy
d=json.load(open(sys.argv[1]))
a=copy.deepcopy(d); a["scenes"][0]["shots"][0]["camera"]["movement"]="teleport"; json.dump(a,open("bad_enum.json","w"))
b=copy.deepcopy(d); b["scenes"][0]["shots"][0]["sfx"][0]["at_s"]=99; json.dump(b,open("bad_sfx.json","w"))
c=copy.deepcopy(d); c["scenes"][0]["shots"][0]["unknown_field"]=1; json.dump(c,open("bad_extra.json","w"))
e=copy.deepcopy(d); e["scenes"][0]["shots"][1]["dialogue"][0]["religious_text"]={"ref":"x y","user_supplied":False}; json.dump(e,open("bad_religious_text.json","w"))
f=copy.deepcopy(d); f["scenes"][0]["shots"][0]["characters"]=["ghost"]; json.dump(f,open("bad_char.json","w"))
EOF2
for b in bad_enum bad_sfx bad_extra bad_religious_text bad_char; do tx validate_rejects_$b 1 $P/validate_shotlist.py $b.json --style-bible "$SB"; done

# --- assemble (cuts + dissolve, short clip padded, still -> Ken Burns)
t assemble $P/assemble.py "$SL" --clips-dir clips --out edit/rough.mp4
python3 - <<'EOF2' && ok "assemble_length_1080x1920_30fps" || bad "assemble_length_1080x1920_30fps"
import json,subprocess
j=json.loads(subprocess.check_output(["ffprobe","-v","error","-show_format","-show_streams","-of","json","edit/rough.mp4"]))
v=[s for s in j["streams"] if s["codec_type"]=="video"][0]
assert (v["width"],v["height"])==(1080,1920) and v["r_frame_rate"]=="30/1", v
assert abs(float(j["format"]["duration"])-14.5)<0.3, j["format"]["duration"]
EOF2

# --- LUTs
t make_luts $P/make_luts.py --out luts
t make_luts_skin_report $P/make_luts.py --report
ffmpeg -y -v error -f lavfi -i "testsrc2=s=640x360:r=24:d=1" -frames:v 1 base.png
ffmpeg -y -v error -i base.png -vf "lut3d=file=luts/identity.cube:interp=tetrahedral" id.png
python3 - <<'EOF2' && ok "identity_lut_roundtrip(<=1 level)" || bad "identity_lut_roundtrip"
from PIL import Image; import numpy as np
a=np.asarray(Image.open("base.png").convert("RGB")).astype(int); b=np.asarray(Image.open("id.png").convert("RGB")).astype(int)
assert np.abs(a-b).max()<=1, np.abs(a-b).max()
EOF2
for l in teal-orange warm-documentary cool-tech mewlith-brand clean-commercial neutral-s-curve; do t lut_apply_$l ffmpeg -y -v error -i base.png -vf "lut3d=file=luts/$l.cube:interp=tetrahedral" out_$l.png; done

# --- colour match
ffmpeg -y -v error -f lavfi -i "testsrc2=s=640x360:r=24:d=3" -c:v libx264 -pix_fmt yuv420p ref.mp4
ffmpeg -y -v error -f lavfi -i "testsrc2=s=640x360:r=24:d=3" -vf "colorbalance=rs=.4:gs=-.1:bs=-.4:rh=.3:bh=-.3,eq=brightness=0.06:saturation=0.7" -c:v libx264 -pix_fmt yuv420p warm.mp4
ffmpeg -y -v error -f lavfi -i "testsrc2=s=640x360:r=24:d=3" -vf "colorbalance=bs=.5:bm=.3:rh=-.3,eq=gamma=1.3:contrast=1.2" -c:v libx264 -pix_fmt yuv420p cold.mp4
t colour_match $P/colour_match.py --ref ref.mp4 --clips warm.mp4 cold.mp4 --outdir match --apply
python3 - <<'EOF2' && ok "colour_match_reduces_distance" || bad "colour_match_reduces_distance"
import json
r=json.load(open("match/report.json"))
for c in r["clips"]: assert c["distance_after_rendered"] < c["distance_before"]*0.6, c
EOF2

# --- audio mix + loudness
t mix_audio $P/mix_audio.py --shotlist "$SL" --timeline edit/rough.mp4.timeline.json --audio-dir audio --music audio/music/M1.wav --out audio/mix.wav --stems audio/stems
python3 - <<'EOF2' && ok "mix_length_14.5s" || bad "mix_length_14.5s"
import subprocess
d=float(subprocess.check_output(["ffprobe","-v","error","-show_entries","format=duration","-of","csv=p=0","audio/mix.wav"]))
assert abs(d-14.5)<0.05, d
EOF2
t assemble_with_mix $P/assemble.py "$SL" --clips-dir clips --out edit/final.mp4 --audio audio/mix.wav
t loudnorm_2pass_video $P/loudnorm_2pass.py edit/final.mp4 final_ln.mp4
ffmpeg -y -v error -f lavfi -i "sine=f=300:d=8,volume=0.05" quiet.wav
t loudnorm_2pass_wav $P/loudnorm_2pass.py quiet.wav loud.wav

# --- QC (good passes, deliberately broken fails)
cp edit/final.mp4.timeline.json final_ln.mp4.timeline.json
t qc_good $P/qc_check.py final_ln.mp4 --shotlist "$SL" --contact-sheet
ffmpeg -y -v error -f lavfi -i "testsrc2=s=1080x1920:r=30:d=4" -f lavfi -i "color=c=black:s=1080x1920:r=30:d=1.5" -f lavfi -i "testsrc2=s=1080x1920:r=30:d=2,loop=loop=90:size=1:start=10" -f lavfi -i "testsrc2=s=1080x1920:r=30:d=3" -f lavfi -i "sine=f=300:d=14.5,volume=0.02" -filter_complex "[0:v][1:v][2:v][3:v]concat=n=4:v=1:a=0[v]" -map "[v]" -map 4:a -c:v libx264 -pix_fmt yuv420p -c:a aac -shortest bad.mp4
tx qc_bad_is_rejected 1 $P/qc_check.py bad.mp4 --shotlist "$SL"

# --- captions
printf '1\n00:00:00,500 --> 00:00:03,000\nআমার রিপোর্টটা শেষ করে দাও। এটা খুব জরুরি এবং আজ রাতেই লাগবে।\n\n' > bn.srt
printf '1\n00:00:00,500 --> 00:00:03,000\nمرحبا بكم في ميوليث\n' > ar.srt
printf '1\n00:00:00,500 --> 00:00:03,000\nDeadlines do not wait, so ask once and get it done.\n' > en.srt
t captions_bn $P/burn_captions.py edit/rough.mp4 bn.srt cap_bn.mp4 --grab 1.5
t captions_ar $P/burn_captions.py edit/rough.mp4 ar.srt cap_ar.mp4 --grab 1.5
t captions_en $P/burn_captions.py edit/rough.mp4 en.srt cap_en.mp4 --grab 1.5
python3 - <<'EOF2' && ok "captions_drawn_in_safe_zone(not top 250px / bottom 400px)" || bad "captions_drawn_in_safe_zone"
from PIL import Image; import numpy as np, subprocess
subprocess.check_call(["ffmpeg","-y","-v","error","-ss","1.5","-i","edit/rough.mp4","-frames:v","1","plain.png"])
plain=np.asarray(Image.open("plain.png").convert("RGB")).astype(int)
for n in ("bn","ar","en"):
    cap=np.asarray(Image.open(f"cap_{n}.mp4.grab.png").convert("RGB")).astype(int)
    m=((cap>235).all(-1)) & ~((plain>150).all(-1))          # white caption pixels that are not in the plain frame
    ys=np.where(m.sum(1)>3)[0]
    assert m.sum()>300, f"{n}: no caption pixels"
    assert ys.min()>=250 and ys.max()<=cap.shape[0]-400+10, (n,int(ys.min()),int(ys.max()))
EOF2
printf '1\n00:00:00,000 --> 00:00:02,000\nমানচিত্র\n' > _tofu.srt
tx captions_uncovered_font_stops 4 $P/burn_captions.py edit/rough.mp4 bn.srt _x.mp4 --check-only --font-family "Noto Sans"

# --- brand mark
python3 $HERE/brand_mark.py edit/rough.mp4 nomark.mp4 >log_brand_default_off.txt 2>&1 && [ ! -e nomark.mp4 ] && grep -q SKIPPED log_brand_default_off.txt && ok "brand_mark_off_by_default" || bad "brand_mark_off_by_default"
t brand_mark $P/brand_mark.py edit/rough.mp4 branded.mp4 --text "My Studio"
ffmpeg -y -v error -ss 1.5 -i branded.mp4 -frames:v 1 branded.png
python3 - <<'EOF2' && ok "brand_mark_drawn_below_top_250px" || bad "brand_mark_drawn_below_top_250px"
from PIL import Image; import numpy as np
b=np.asarray(Image.open("branded.png").convert("RGB")).astype(int); p=np.asarray(Image.open("plain.png").convert("RGB")).astype(int)
d=np.abs(b-p).sum(-1)>150
ys=np.where(d[:700,:400].any(1))[0]; assert len(ys)>5 and ys.min()>=250, (len(ys), ys.min() if len(ys) else None)
EOF2

# --- consent gate
ffmpeg -y -v error -f lavfi -i "sine=f=200:d=2" stmt.wav; ffmpeg -y -v error -f lavfi -i "sine=f=250:d=6" voiceref.wav; ffmpeg -y -v error -f lavfi -i "sine=f=300:d=6" otherref.wav
G="$HERE/consent_gate.py"; mkdir -p cproj
tx consent_refuses_without_record 3 python3 $G check --project cproj --speaker Speaker --reference-audio voiceref.wav
tx consent_refuses_public_figure 3 python3 $G register --project cproj --speaker "Famous Person" --relationship consenting-person --public-figure --statement-audio stmt.wav --reference-audio voiceref.wav --scope x
t consent_register python3 $G register --project cproj --speaker Speaker --relationship self --statement-audio stmt.wav --reference-audio voiceref.wav --scope "Mewlith promos" --expires 2099-01-01
t consent_allows_registered python3 $G check --project cproj --speaker Speaker --reference-audio cproj/consent/speaker/reference_voice.wav
tx consent_refuses_other_reference 3 python3 $G check --project cproj --speaker Speaker --reference-audio otherref.wav
tx consent_refuses_unwatermarked 3 python3 $G log-output --project cproj --speaker Speaker --output stmt.wav --engine chatterbox --watermarked no
t consent_logs_watermarked python3 $G log-output --project cproj --speaker Speaker --output stmt.wav --engine chatterbox --watermarked yes
t consent_chain_verifies python3 $G verify --project cproj
sed -i 's/Mewlith promos/anything/' cproj/consent/CONSENT_LOG.jsonl
tx consent_detects_tampering 3 python3 $G check --project cproj --speaker Speaker --reference-audio cproj/consent/speaker/reference_voice.wav

# --- generation planner / project scaffold
t init_project $P/init_project.py Demo --root proj
t gen_jobs $P/gen_jobs.py "$SL" --style-bible "$SB" --outdir gen --project-root proj/Demo
t run_flux_jobs_dry_run $P/run_flux_jobs.py gen/jobs.jsonl --dry-run
t py_compile python3 -m py_compile $HERE/*.py

# --- worldwide: scripts, presets, voices, providers, fallback import, AI label
printf '1\n00:00:00,000 --> 00:00:02,000\n你好，世界。这是一个测试。\n' > zh.srt
python3 $HERE/burn_captions.py edit/rough.mp4 zh.srt _zh.mp4 --lang zh-Hans --check-only >log_captions_cjk_font_check.txt 2>&1; rc=$?
if [ "$rc" = 0 ]; then ok "captions_cjk_font_check"; elif [ "$rc" = 4 ] && grep -q "Noto Sans SC" log_captions_cjk_font_check.txt; then ok "captions_cjk_missing_font_names_noto (exit 4 as expected)"; else bad "captions_cjk_font_check (exit $rc)"; fi
t presets_list $P/presets.py list
t presets_show_tiktok $P/presets.py show tiktok
t loudnorm_platform_broadcast_eu $P/loudnorm_2pass.py audio/S01-01_vo.wav ln_eu.wav --platform broadcast_eu
tx loudnorm_unknown_platform_refused 2 $P/loudnorm_2pass.py audio/S01-01_vo.wav ln_x.wav --platform nowhere
t tts_voices_hindi $P/tts_voices.py hi
t engine_registry_valid $P/_registry.py
python3 $HERE/tts_voices.py ur 2>&1 | grep -qi "no commercially usable open voice" && ok "tts_voices_ur_says_no_open_voice" || bad "tts_voices_ur_says_no_open_voice"
t providers_doc_in_sync $P/providers_md.py --check
t prompt_pack_video $P/prompt_pack.py "$SL" --style-bible "$SB" --shot S01-01 --kind video
t prompt_pack_image_midjourney_variant sh -c "$P/prompt_pack.py $SL --style-bible $SB --shot S01-01 --kind image | grep -q -- '--ar 9:16 --seed 1001'"
tx prompt_pack_unknown_shot_refused 2 $P/prompt_pack.py "$SL" --shot S09-09
mkdir -p imp/script && cp "$SL" imp/script/shotlist.json
tx import_refuses_url 2 $P/import_asset.py imp --shot S01-01 --file http://example.com/a.mp4 --kind video
t import_dry_run $P/import_asset.py imp --shot S01-01 --file clips/S01-02.mp4 --kind video --provider luma --plan free --dry-run
t import_video $P/import_asset.py imp --shot S01-01 --file clips/S01-02.mp4 --kind video --provider luma --plan free
python3 $HERE/validate_shotlist.py imp/script/shotlist.json >/dev/null 2>&1 && [ -f imp/gen/video/S01-01.mp4 ] && grep -q "Luma Dream Machine" imp/CREDITS.md && ok "import_registers_shotlist_and_credits" || bad "import_registers_shotlist_and_credits"
t ai_label_metadata $P/ai_label.py edit/rough.mp4 labelled.mp4 --credits imp/CREDITS.md
ffprobe -v error -show_entries format_tags=ai_generated -of default=nw=1:nk=1 labelled.mp4 | grep -q true && ok "ai_label_metadata_written" || bad "ai_label_metadata_written"

echo; echo "RESULT: $PASS passed, $FAIL failed   (workdir $W)"
[ "$FAIL" = 0 ]
