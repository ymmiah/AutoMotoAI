"""Phase 4.0 (G8): compare theme x layout screenshots against committed baselines.

A visual regression must FAIL CI, not just upload an artefact. Run after
``node apps/desktop/test/visual-regression.cjs``:

    python scripts/ci/compare_visual_baselines.py \
        --shots visual-shots --baselines tests/visual-baselines --diff-out visual-diffs

A shot fails when its size differs from the baseline, when more than 1% of
pixels differ by more than 12/255 in any channel, or when the mean absolute
channel difference exceeds 2.0. The thresholds absorb sub-pixel font
rendering differences between runners while catching any real theme, layout
or contrast change. Diff images (differing pixels in red) are written to
--diff-out for the failing shots. Exit code is 1 on any failure.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PIL import Image, ImageChops

CHANNEL_THRESHOLD = 12
MAX_DIFFERING_FRACTION = 0.01
MAX_MEAN_ABS_DIFF = 2.0


def compare(shot: Path, baseline: Path) -> tuple[float, float]:
    """Return (differing-pixel fraction, mean absolute channel difference)."""
    with Image.open(shot) as a, Image.open(baseline) as b:
        a = a.convert("RGB")
        b = b.convert("RGB")
        if a.size != b.size:
            raise ValueError(f"size differs: shot {a.size} vs baseline {b.size}")
        diff = ImageChops.difference(a, b)
        raw = diff.tobytes()
        differing = sum(
            1 for i in range(0, len(raw), 3) if max(raw[i:i + 3]) > CHANNEL_THRESHOLD)
        mean = sum(raw) / len(raw)
        return differing / (len(raw) // 3), mean


def diff_image(shot: Path, baseline: Path, out: Path) -> None:
    with Image.open(shot) as a, Image.open(baseline) as b:
        a = a.convert("RGB")
        b = b.convert("RGB")
        diff = ImageChops.difference(a, b).convert("L")
        mask = diff.point(lambda v: 255 if v > CHANNEL_THRESHOLD else 0)
        red = Image.new("RGB", a.size, (0, 0, 0))
        red.paste((255, 0, 0), mask=mask)
        red.save(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shots", required=True, type=Path)
    parser.add_argument("--baselines", required=True, type=Path)
    parser.add_argument("--diff-out", required=True, type=Path)
    args = parser.parse_args(argv)

    baselines = sorted(args.baselines.glob("*.png"))
    if not baselines:
        print(f"no baselines found in {args.baselines}")
        return 1
    args.diff_out.mkdir(parents=True, exist_ok=True)
    failures: list[str] = []
    for baseline in baselines:
        shot = args.shots / baseline.name
        if not shot.is_file():
            failures.append(f"{baseline.name}: missing shot")
            print(f"FAIL {baseline.name}: missing shot")
            continue
        try:
            fraction, mean = compare(shot, baseline)
        except ValueError as exc:
            failures.append(f"{baseline.name}: {exc}")
            print(f"FAIL {baseline.name}: {exc}")
            continue
        status = "ok" if fraction <= MAX_DIFFERING_FRACTION and mean <= MAX_MEAN_ABS_DIFF else "FAIL"
        print(f"{status} {baseline.name}: differing={fraction:.4%} mean_abs_diff={mean:.2f}")
        if status == "FAIL":
            failures.append(
                f"{baseline.name}: differing={fraction:.4%} mean_abs_diff={mean:.2f}")
            diff_image(shot, baseline, args.diff_out / (baseline.stem + ".diff.png"))
    if failures:
        print(f"visual regression: {len(failures)} of {len(baselines)} shots differ")
        for failure in failures:
            print(f"  - {failure}")
        return 1
    print(f"visual baselines match: {len(baselines)} shots")
    return 0


if __name__ == "__main__":
    sys.exit(main())
