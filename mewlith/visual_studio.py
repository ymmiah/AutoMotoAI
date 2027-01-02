"""Authenticated Visual Studio editor API.

The browser edits a validated canvas specification. The same renderer is used for
previews and exports, so what users see is the actual produced output. Previews
never write files; saved drafts and exports live in each user's own workspace.
"""
from __future__ import annotations

import base64
import io
import json
import re
import secrets
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from PIL import Image

from mewlith import sandbox, tenancy
from mewlith.visual_foundation import ICONS, THEMES, VisualError, compile_scene
from mewlith.visual_fonts import FONTS
from mewlith.visual_templates import (
    SIZE_PRESETS, list_templates, save_user_template, template_spec)
from mewlith.visual_renderer import raster, quality, repair_text_fitting, sequence_stages
from mewlith.visual_art_tools import visual_create
from mewlith.visual_projects import image_project, save_project, mode as output_mode_check
from mewlith.tools import ToolContext, ToolFailed

router = APIRouter(prefix="/api/visual/studio", tags=["visual-studio"])
FORMATS = {"png", "jpg", "svg", "pdf", "pptx", "gif"}
MAX_SPEC_BYTES = 48 * 1024
DIR = "artifacts/visual-studio"


class DesignIn(BaseModel):
    spec: dict[str, Any]
    name: str = Field("Untitled design", max_length=100)


class ExportIn(DesignIn):
    format: str = Field("png", max_length=8)
    animation: dict[str, Any] | None = None
    output_mode: str = Field("flat", max_length=8)
    # Phase 4.1 export quality (contracts §4). Defaults keep today's behaviour:
    # 1x, 96 dpi, opaque, flattened raster PDF.
    scale: int = Field(1, ge=1, le=3)
    dpi: int = Field(96, ge=96, le=300)
    transparent: bool = False
    pdf_vector: bool = False


class ImportIn(BaseModel):
    path: str = Field(..., min_length=1, max_length=1000)


class GenerateIn(BaseModel):
    """Layout-10 prompt bar: describe it, pick a kind, Make it / Variation.

    ``variation`` accepts the frontend's boolean (with its incrementing
    ``seed``) or a direct integer/numeric string from API callers; see
    :func:`mewlith.visual_generate.effective_variation`.
    """
    prompt: str = Field(..., min_length=1, max_length=500)
    kind: Literal["logo", "image", "gif", "svg"] = "image"
    variation: bool | Annotated[int, Field(ge=-1_000_000, le=1_000_000)] | Annotated[str, Field(max_length=64)] | None = None
    seed: int | None = Field(None, ge=-1_000_000, le=1_000_000)


class PreviewIn(DesignIn):
    frame: float | None = Field(None, ge=0, lt=1)
    animation: dict[str, Any] | None = None


def _auth(request: Request) -> None:
    # Imported lazily to avoid a server -> visual_studio -> server import cycle.
    from mewlith import server
    server._authorise(request)


def _root() -> Path:
    return sandbox.default_root().resolve()


def _design_dir() -> Path:
    path = sandbox.resolve(DIR, base=_root(), allow_outside=False)
    return path


def _validate(spec: dict[str, Any]) -> dict[str, Any]:
    # Bounded JSON before model processing, image decoding, or rendering.
    try:
        encoded = json.dumps(spec, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise HTTPException(422, f"invalid design JSON: {exc}") from None
    if len(encoded.encode("utf-8")) > MAX_SPEC_BYTES:
        raise HTTPException(413, "design exceeds the 48 KB specification limit")
    if "slides" in spec:
        raise HTTPException(422, "the interactive editor handles one canvas; export multi-slide decks through the agent")

    # Uploaded media must belong to the authenticated user's workspace only,
    # not the extra folders granted for a separate task or the host's filesystem.
    paths = []
    if spec.get("brand_logo"):
        paths.append(spec["brand_logo"])
    if spec.get("layout") == "hero" and spec.get("image"):
        paths.append(spec["image"])
    for el in spec.get("elements", []) if isinstance(spec.get("elements"), list) else []:
        if isinstance(el, dict) and el.get("type") == "image":
            paths.append(el.get("path"))
    for p in paths:
        if not isinstance(p, str) or not p or Path(p).is_absolute():
            raise HTTPException(422, "image sources must be relative files inside your workspace")
        try:
            resolved = sandbox.resolve(p, base=_root(), allow_outside=False)
        except sandbox.SandboxError:
            raise HTTPException(422, "image source is outside your workspace") from None
        if not resolved.is_file():
            raise HTTPException(422, "referenced source image does not exist")
    return spec


def _compiled(spec: dict[str, Any]) -> dict[str, Any]:
    try:
        scene = compile_scene(_validate(spec))
        # Reject malformed keyframes when saving or reopening native drafts,
        # not only when a GIF export is requested.
        motion = spec.get("animation")
        if isinstance(motion, dict) and motion.get("effect") == "keyframes":
            from mewlith.visual_motion import validate_keyframes
            validate_keyframes(scene, motion)
        repair_text_fitting(scene)
        warnings = quality(scene)
    except (VisualError, ValueError, OSError) as exc:
        raise HTTPException(422, str(exc)[:1000]) from None
    if warnings:
        raise HTTPException(422, "visual quality check failed: " + "; ".join(warnings[:5])[:1300])
    return scene


def _name(name: str) -> str:
    slug = re.sub(r"[^a-z0-9-]+", "-", name.lower().strip()).strip("-")
    return (slug[:44].strip("-") or "design")


def _filename(name: str, suffix: str) -> str:
    return f"{_name(name)}-{secrets.token_hex(6)}.{suffix}"


def _limit() -> int | None:
    if not tenancy.multiuser():
        return None
    from mewlith import accounts
    return int(float(accounts.get_setting("storage_mb")) * 1024 * 1024)


def _quota_check(additional: int = 0) -> None:
    limit = _limit()
    if limit is None:
        return
    from mewlith import server
    if server._dir_size(_root()) + additional > limit:
        raise HTTPException(413, "workspace storage limit reached; remove files before exporting")


def _write_design(name: str, spec: dict[str, Any]) -> str:
    folder = _design_dir()
    folder.mkdir(parents=True, exist_ok=True)
    filename = _filename(name, "design.json")
    target = sandbox.resolve(f"{DIR}/{filename}", base=_root(), allow_outside=False)
    payload = json.dumps({"schema": 1, "name": name, "spec": spec},
                         ensure_ascii=False, indent=2).encode("utf-8")
    _quota_check(len(payload))
    with target.open("xb") as f:
        f.write(payload)
    return target.relative_to(_root()).as_posix()


@router.get("/presets")
def presets(request: Request):
    _auth(request)
    from mewlith.visual_foundation import ICONS
    return {"themes": list(THEMES), "layouts": ["workflow", "cards", "hero", "canvas"],
            "output_modes": ["flat", "layered"],
            "formats": sorted(FORMATS), "animation_effects": ["flow", "pulse", "float", "reveal", "sequence", "keyframes"],
            # Phase 4.1: canvas height extended to 1920 for the social-story
            # and flyer presets (see visual_foundation bounds).
            "size_limits": {"width": [640, 1920], "height": [400, 1920], "gif_pixels": 1_000_000},
            "fonts": [{"id": font_id, "label": entry["label"],
                       "svg_family": entry["svg_family"],
                       "pptx_family": entry["pptx_family"]}
                      for font_id, entry in FONTS.items()],
            # Palettes are served, not hardcoded in the editor: the server's
            # six tones per theme win over the editor's old three.
            "palettes": {name: dict(tokens) for name, tokens in THEMES.items()},
            "templates": list_templates(),
            "size_presets": list(SIZE_PRESETS.values()),
            "icons": sorted(ICONS),
            "export_options": {"scales": [1, 2, 3], "dpis": [96, 150, 300],
                               "transparent_png": True, "vector_pdf": True}}


class TemplateSaveIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    spec: dict[str, Any]


@router.get("/templates")
def templates(request: Request):
    """Template library metadata (built-ins plus saved user templates)."""
    _auth(request)
    return {"templates": list_templates(),
            "size_presets": list(SIZE_PRESETS.values())}


@router.get("/templates/{template_id}")
def template(request: Request, template_id: str,
             theme: str = "illustrated-workflow"):
    """Build the design spec for one template in the requested theme."""
    _auth(request)
    try:
        spec = template_spec(template_id, theme)
    except (VisualError, ValueError) as exc:
        raise HTTPException(422, str(exc)[:1000]) from None
    return {"id": template_id, "theme": theme, "spec": spec}


@router.post("/templates/save")
def save_template(body: TemplateSaveIn, request: Request):
    """Save the current design as a reusable user template."""
    _auth(request)
    try:
        template_id = save_user_template(body.name, body.spec)
    except (VisualError, ValueError) as exc:
        raise HTTPException(422, str(exc)[:1000]) from None
    return {"id": template_id, "message": "Template saved"}


@router.post("/preview")
def preview(body: PreviewIn, request: Request):
    _auth(request)
    scene = _compiled(body.spec)
    try:
        if body.frame is not None:
            config=body.animation or body.spec.get("animation") or {}
            if not isinstance(config,dict) or config.get("effect") not in {"sequence","keyframes"}:
                raise VisualError("timeline frame preview requires a sequence or keyframe animation")
            if config["effect"]=="sequence":
                sequence_stages(scene,config)
            else:
                from mewlith.visual_motion import validate_keyframes
                validate_keyframes(scene,config)
            im = raster(scene,progress=body.frame,effect=config["effect"],animation=config)
        else:
            im = raster(scene)
        data = io.BytesIO()
        im.save(data, format="PNG", optimize=True)
    except (VisualError, OSError, ValueError) as exc:
        raise HTTPException(422, str(exc)[:1000]) from None
    if data.tell() > 4 * 1024 * 1024:
        raise HTTPException(413, "rendered preview exceeds 4 MB")
    return {"image": "data:image/png;base64," + base64.b64encode(data.getvalue()).decode("ascii"),
            "width": scene["width"], "height": scene["height"],
            "adjustments": scene.get("text_repairs", []), "frame": body.frame,
            "quality": "passed structural checks; manual visual review required"}


@router.post("/animation-preview")
def animation_preview(body: PreviewIn, request: Request):
    """Real, on-demand GIF playback; no files written or per-frame requests."""
    _auth(request)
    scene = _compiled(body.spec)
    config = body.animation or body.spec.get("animation") or {}
    try:
        from mewlith.visual_motion import validate_keyframes
        if not isinstance(config, dict) or config.get("effect") != "keyframes":
            raise VisualError("animation playback requires a keyframe timeline")
        validate_keyframes(scene, config)
        frames, ms, loops = (config.get("frames", 20), config.get("duration_ms", 110),
                             config.get("loop", 0))
        if any(isinstance(v, bool) or not isinstance(v, int) for v in (frames, ms, loops)):
            raise VisualError("frame count, duration and loop must be integers")
        if not 8 <= frames <= 48 or not 50 <= ms <= 500 or not 0 <= loops <= 20:
            raise VisualError("GIF needs 8-48 frames, 50-500ms and loop 0-20")
        if scene["width"] * scene["height"] > 1_000_000:
            raise VisualError("animation preview canvas exceeds one megapixel")
        scale = min(1.0, 720 / max(scene["width"], scene["height"]))
        count = min(frames, 24)
        duration = min(1000, round(ms * frames / count))
        samples = [raster(scene, scale=scale, progress=i / (count - 1),
                          effect="keyframes", animation=config) for i in range(count)]
        palette = samples[-1].quantize(colors=192)
        paletted = [image.quantize(palette=palette, dither=Image.Dither.NONE)
                    for image in samples]
        stream = io.BytesIO()
        paletted[0].save(stream, format="GIF", save_all=True,
                         append_images=paletted[1:], duration=duration,
                         loop=loops, disposal=2, optimize=False)
        if stream.tell() > 4 * 1024 * 1024:
            raise VisualError("animation playback exceeds the 4 MB preview limit")
        stream.seek(0)
        with Image.open(stream) as check:
            if getattr(check, "n_frames", 1) < 2:
                raise VisualError("animation is static; adjust the keyframes")
    except (VisualError, OSError, ValueError) as exc:
        raise HTTPException(422, str(exc)[:800]) from None
    return {"image": "data:image/gif;base64," + base64.b64encode(stream.getvalue()).decode("ascii"),
            "frames": count, "duration_ms": duration,
            "message": "Real animated preview; original source assets are unchanged"}


@router.post("/repair")
def propose_repair(body: DesignIn, request: Request):
    """Return non-destructive suggested fixes and an optional real preview.

    The client must call its own Undo-tracked Apply action explicitly. No saved
    draft, original asset, or export is rewritten by this endpoint.
    """
    _auth(request)
    from mewlith.visual_repair import propose
    try:
        spec=_validate(body.spec)
        report=propose(spec)
        report["preview"]=None
        report["original_preview"]=None
        # A before-preview may depict an invalid layout. It is informational
        # only: preview/export/save still require full structural validation.
        try:
            original_scene=compile_scene(spec)
            original_image=io.BytesIO()
            raster(original_scene).save(original_image,format="PNG",optimize=True)
            if original_image.tell()<=4*1024*1024:
                report["original_preview"]="data:image/png;base64,"+base64.b64encode(original_image.getvalue()).decode("ascii")
        except (VisualError,ValueError,TypeError,OSError):
            # Text overflow and invalid geometry may be impossible to render.
            # Always return the issue list rather than an invented preview.
            pass
        if report["changed"] and not report["remaining_issues"]:
            scene=_compiled(report["proposed_spec"])
            result=io.BytesIO()
            raster(scene).save(result,format="PNG",optimize=True)
            if result.tell()<=4*1024*1024:
                report["preview"]="data:image/png;base64,"+base64.b64encode(result.getvalue()).decode("ascii")
        return report
    except (VisualError,ValueError,TypeError,OSError) as exc:
        raise HTTPException(422,str(exc)[:1000]) from None

@router.post("/ai-review")
def ai_review(body: DesignIn, request: Request):
    """Explicit, local-only vision analysis. No cloud fallback or file writes.

    The screenshot and editable geometry are sent only to an Ollama instance
    bound to the loopback interface, on a user-initiated request.
    """
    _auth(request)
    from mewlith.visual_ai_review import analyse
    try:
        return analyse(_validate(body.spec))
    except (VisualError, ValueError, TypeError, OSError) as exc:
        raise HTTPException(422, str(exc)[:800]) from None


@router.post("/generate")
def generate(body: GenerateIn, request: Request):
    """Generate an editable layered design from a prompt, locally.

    Deterministic procedural composition (no model call, no network, no
    files written): the returned ``spec`` is the same canvas schema the
    editor already loads, with grouped movable layers, and it is put
    through the same compile/quality gate as preview/save/export before
    it is returned. ``kind="gif"`` specs carry group keyframes, so the
    animation preview and GIF export work on them unchanged.
    """
    _auth(request)
    from mewlith.visual_generate import generate_design
    try:
        result = generate_design(body.prompt, body.kind, body.variation,
                                 body.seed)
    except VisualError as exc:
        raise HTTPException(422, str(exc)[:1000]) from None
    _compiled(result["spec"])
    return result


@router.post("/save")
def save(body: DesignIn, request: Request):
    _auth(request)
    _compiled(body.spec)
    _quota_check()
    try:
        file = _write_design(body.name, body.spec)
    except OSError as exc:
        raise HTTPException(500, f"could not save design: {exc}") from None
    return {"path": file, "message": "editable design draft saved"}


@router.get("/list")
def list_designs(request: Request):
    _auth(request)
    folder = _design_dir()
    if not folder.is_dir():
        return {"designs": []}
    found = []
    for p in sorted(folder.glob("*.design.json"), key=lambda q: q.stat().st_mtime, reverse=True)[:40]:
        if p.is_symlink() or not p.is_file() or p.stat().st_size > 512 * 1024:
            continue
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
            title = str(raw.get("name", "Untitled design"))[:100]
        except (OSError, ValueError, AttributeError):
            continue
        found.append({"path": p.relative_to(_root()).as_posix(), "name": title,
                      "modified": int(p.stat().st_mtime)})
    return {"designs": found}


@router.get("/load")
def load(request: Request, path: str):
    _auth(request)
    try:
        p = sandbox.resolve(path, base=_root(), allow_outside=False)
        p.relative_to(_design_dir())
    except (ValueError, sandbox.SandboxError):
        raise HTTPException(403, "design is outside your Visual Studio directory") from None
    if p.is_symlink() or not p.is_file() or not p.name.endswith(".design.json"):
        raise HTTPException(404, "design not found")
    if p.stat().st_size > 512 * 1024:
        raise HTTPException(413, "saved design is too large")
    try:
        obj = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(obj, dict):
            raise ValueError("unsupported design file")
        if obj.get("schema") == 2:
            from mewlith.visual_documents import _pages
            valid_pages, _ = _pages(obj.get("pages"))
            return {"name": str(obj.get("name", "Untitled design"))[:100],
                    "schema": 2, "pages": valid_pages}
        if obj.get("schema") != 1 or not isinstance(obj.get("spec"), dict):
            raise ValueError("unsupported design schema")
        _compiled(obj["spec"])
    except (ValueError, OSError) as exc:
        raise HTTPException(422, f"saved design is invalid: {exc}") from None
    return {"name": str(obj.get("name", "Untitled design"))[:100], "schema": 1,
            "spec": obj["spec"]}


@router.post("/import")
def import_artwork(body: ImportIn,request: Request):
    """Open any supported workspace picture as a single unmodified art layer.

    If a Mewlith-generated image has an existing editable native project in
    its provenance manifest, reopen that project instead of flattening it.
    """
    _auth(request)
    from mewlith.visual_projects import _relative_image
    raw=body.path
    if Path(raw).is_absolute():
        raise HTTPException(422,"choose an image inside your own workspace")
    try:
        p=sandbox.resolve(raw,base=_root(),allow_outside=False)
        relative=p.relative_to(_root()).as_posix()
    except (sandbox.SandboxError,ValueError):
        raise HTTPException(422,"image path must remain inside your workspace") from None
    if not p.is_file() or p.is_symlink() or p.stat().st_size>24*1024*1024:
        raise HTTPException(422,"image does not exist or exceeds the 24 MB source limit")
    # Native layer projects are intentionally kept when already available.
    manifest=p.with_name(p.name+".visual.json")
    if manifest.is_file() and manifest.stat().st_size<64000:
        try:
            import hashlib
            info=json.loads(manifest.read_text(encoding="utf-8"))
            project=info.get("editable_project")
            if (project and info.get("output_sha256")==hashlib.sha256(p.read_bytes()).hexdigest()
                    and isinstance(project,str) and not Path(project).is_absolute()):
                saved=load(request=request,path=project)
                return {**saved,"draft":project,"layer_source":"native",
                        "note":"Original editable vector/text layers were recovered from Mewlith's saved design."}
        except (OSError,ValueError,HTTPException,TypeError):
            pass  # Invalid manifests are untrusted; fall back to the actual pixels.
    created_frame=None
    try:
        if p.suffix.lower()==".gif":
            # A GIF is multiple raster frames, not magically editable vector art.
            # Decode only its first frame, preserving the source GIF unchanged.
            filename=_filename(p.stem+"-first-frame","png")
            dest=_design_dir()/filename
            with Image.open(p) as im:
                if im.width*im.height>36_000_000:
                    raise VisualError("image exceeds 36 megapixels")
                frame=im.convert("RGBA")
                buf=io.BytesIO()
                frame.save(buf,format="PNG")
            preview_bytes=buf.getvalue()
            if len(preview_bytes)>24*1024*1024:
                raise VisualError("GIF's extracted frame exceeds 24 MB")
            _quota_check(len(preview_bytes))
            dest.parent.mkdir(parents=True,exist_ok=True)
            with dest.open("xb") as stream:
                stream.write(preview_bytes)
            created_frame=dest
            relative=dest.relative_to(_root()).as_posix()
        else:
            _relative_image(relative,_root())
        spec=image_project(relative,_root())
        _compiled(spec)
        _quota_check()
        project=_write_design(p.stem,spec)
    except HTTPException:
        if created_frame: created_frame.unlink(missing_ok=True)
        raise
    except (VisualError,OSError,ValueError) as exc:
        if created_frame: created_frame.unlink(missing_ok=True)
        raise HTTPException(422,str(exc)[:1000]) from None
    return {"name":p.stem[:100],"spec":spec,"draft":project,
            "layer_source":"raster","note":"Imported artwork is a single image layer. "
            "You can add separate editable text, shapes and icons. No hidden AI layers were reconstructed."}


@router.post("/export")
def export(body: ExportIn, request: Request, artifact_scope: str | None = None):
    _auth(request)
    from mewlith import studio_exports
    scope = studio_exports.prepare(request, artifact_scope)
    fmt = body.format.lower()
    if fmt not in FORMATS:
        raise HTTPException(422, "unsupported export format")
    if body.scale not in {1, 2, 3}:
        raise HTTPException(422, "export scale must be 1, 2 or 3")
    if body.dpi not in {96, 150, 300}:
        raise HTTPException(422, "export DPI must be 96, 150 or 300")
    if body.transparent and fmt != "png":
        raise HTTPException(422, "transparent export is PNG only")
    if body.pdf_vector and fmt != "pdf":
        raise HTTPException(422, "vector PDF is PDF only")
    _compiled(body.spec)
    try: output_mode_check(body.output_mode)
    except VisualError as exc: raise HTTPException(422,str(exc)) from None
    _quota_check()
    filename = _filename(body.name, fmt)
    target = sandbox.resolve(f"{DIR}/{filename}", base=_root(), allow_outside=False)
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        message = visual_create(ToolContext(), str(target), body.spec, body.animation,
                                output_mode=body.output_mode, scale=body.scale,
                                dpi=body.dpi, transparent=body.transparent,
                                pdf_vector=body.pdf_vector)
    except (ToolFailed, VisualError, OSError, ValueError) as exc:
        raise HTTPException(422, str(exc)[:1200]) from None
    sidecar = target.with_name(target.name + ".visual.json")
    draft=None
    try:
        metadata=json.loads(sidecar.read_text(encoding="utf-8"))
        draft=metadata.get("editable_project")
        _quota_check()
    except (OSError,ValueError,HTTPException) as exc:
        target.unlink(missing_ok=True)
        sidecar.unlink(missing_ok=True)
        if draft:
            (_root()/draft).unlink(missing_ok=True)
        if isinstance(exc,HTTPException): raise
        raise HTTPException(500,f"could not finish output: {exc}") from None
    return studio_exports.attach(scope, {"path": target.relative_to(_root()).as_posix(),
            "manifest": sidecar.relative_to(_root()).as_posix(),
            "draft": draft, "output_mode": body.output_mode, "format": fmt,
            "export_options": {"scale": body.scale, "dpi": body.dpi,
                               "transparent": body.transparent, "pdf_vector": body.pdf_vector},
            "message": message}, "visual_export", target=target, display_name=body.name+"."+fmt)
