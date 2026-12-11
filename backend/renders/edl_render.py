"""Full server-side EDL renderer.

The browser editor stores the whole timeline as JSON (the EDL). This module
turns that EDL into one native FFmpeg filter graph:

* the bottom video track is laid onto a black/background canvas
* upper video tracks, images, stickers and text/captions are overlaid in
  timeline order
* clips honour start/end, source trims, speed, volume, transform, filters,
  edge transitions and keyframed position/scale/rotation where FFmpeg can
  evaluate them per frame
* video sound and audio-track clips are trimmed, retimed, gained, delayed to
  their timeline position and mixed over a silent bed

Only assets owned by the render-job owner may be used. A storage key embedded
in the EDL is never trusted on its own: the asset is resolved through the
database (by asset id and/or storage key) and ownership is enforced.
"""
from __future__ import annotations

import json
import math
import os
import re
import subprocess
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Optional

from django.db.models import Q

from projects.models import Asset
from projects.storage import download_to_path


class RenderCancelled(Exception):
    """Raised when the owning user cancels a running render."""


ProgressCallback = Callable[[int], None]
CancelCallback = Callable[[], bool]


# ---------------------------------------------------------------------------
# Small numeric / parsing helpers
# ---------------------------------------------------------------------------

def _num(value, default=0.0) -> float:
    try:
        if value is None or value == '':
            return float(default)
        return float(value)
    except (TypeError, ValueError):
        return float(default)


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _fmt(value: float) -> str:
    return f"{float(value):.6f}".rstrip('0').rstrip('.') or '0'


def _even(value: float) -> int:
    return max(2, int(round(float(value) / 2.0)) * 2)


def _first(clip: dict, *names, default=None):
    for name in names:
        if clip.get(name) is not None:
            return clip.get(name)
    return default


def _parse_color(value, default=(0, 0, 0, 255)):
    """Parse the small colour vocabulary used by the editor into RGBA."""
    if value is None:
        return default
    if isinstance(value, (list, tuple)) and len(value) >= 3:
        alpha = int(value[3]) if len(value) > 3 else 255
        return (
            int(_clamp(_num(value[0]), 0, 255)),
            int(_clamp(_num(value[1]), 0, 255)),
            int(_clamp(_num(value[2]), 0, 255)),
            int(_clamp(alpha, 0, 255)),
        )
    text = str(value).strip().lower()
    if text in ('', 'transparent', 'none'):
        return (0, 0, 0, 0)
    named = {
        'black': (0, 0, 0, 255), 'white': (255, 255, 255, 255),
        'red': (255, 0, 0, 255), 'green': (0, 128, 0, 255),
        'blue': (0, 0, 255, 255), 'yellow': (255, 255, 0, 255),
        'gray': (128, 128, 128, 255), 'grey': (128, 128, 128, 255),
    }
    if text in named:
        return named[text]
    m = re.match(r'rgba?\(([^)]+)\)', text)
    if m:
        parts = [p.strip() for p in m.group(1).split(',')]
        nums = []
        for part in parts[:4]:
            if part.endswith('%'):
                nums.append(_num(part[:-1]) * 2.55)
            elif part.endswith('a') or '.' in part and nums and len(nums) == 3:
                nums.append(_num(part) * 255)
            else:
                nums.append(_num(part))
        while len(nums) < 4:
            nums.append(255)
        return tuple(int(_clamp(n, 0, 255)) for n in nums[:4])
    text = text.lstrip('#')
    if re.fullmatch(r'[0-9a-f]{3}', text):
        text = ''.join(c * 2 for c in text) + 'ff'
    if re.fullmatch(r'[0-9a-f]{6}(?:[0-9a-f]{2})?', text):
        if len(text) == 6:
            text += 'ff'
        return tuple(int(text[i:i + 2], 16) for i in (0, 2, 4, 6))
    return default


def _ffmpeg_color(value, default='0x000000') -> str:
    r, g, b, a = _parse_color(value, (0, 0, 0, 255))
    if a == 0:
        return 'black@0.0'
    if a < 255:
        return f'0x{r:02x}{g:02x}{b:02x}@{(a / 255):.4f}'
    return f'0x{r:02x}{g:02x}{b:02x}'


# ---------------------------------------------------------------------------
# Normalised clip model
# ---------------------------------------------------------------------------

@dataclass
class PreparedClip:
    raw: dict
    track_id: str
    track_kind: str
    track_index: int
    clip_index: int
    type: str
    start: float
    end: float
    source_start: float
    source_end: float
    source_span: float
    speed: float
    volume: float
    x: float = 0.0
    y: float = 0.0
    scale: float = 1.0
    opacity: float = 1.0
    rotation: float = 0.0
    filter_name: str = 'none'
    filter_intensity: float = 100.0
    brightness: float = 0.0
    contrast_adj: float = 0.0
    saturation_adj: float = 0.0
    lift: float = 0.0
    gamma_wheel: float = 0.0
    gain_wheel: float = 0.0
    temperature: float = 0.0
    fade_in: float = 0.0
    fade_out: float = 0.0
    chroma_key: bool = False
    chroma_color: str = '#00ff00'
    chroma_similarity: float = 0.35
    track_muted: bool = False
    track_solo: bool = False
    track_hidden: bool = False
    text_animation: str = 'none'
    text_animation_duration: float = 0.6
    transition: str = 'cut'
    transition_duration: float = 0.5
    keyframes: list = field(default_factory=list)
    asset: Optional[Asset] = None
    local_path: str = ''
    text_path: str = ''
    input_index: Optional[int] = None
    natural_width: int = 0
    natural_height: int = 0
    has_audio: bool = False

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)


def _normalise_clips(edl: dict) -> list[PreparedClip]:
    clips: list[PreparedClip] = []
    tracks = edl.get('tracks') or []
    for track_index, track in enumerate(tracks):
        if not isinstance(track, dict):
            continue
        track_id = str(track.get('id') or '')
        track_kind = str(track.get('kind') or 'video').lower()
        for clip_index, raw in enumerate(track.get('clips') or []):
            if not isinstance(raw, dict):
                continue
            start = max(0.0, _num(_first(raw, 'start'), 0.0))
            end = _num(_first(raw, 'end'), start + 5.0)
            if end <= start:
                end = start + 0.1
            speed = _num(_first(raw, 'speed'), 1.0)
            if speed <= 0:
                speed = 1.0
            speed = _clamp(speed, 0.05, 16.0)
            source_start = max(0.0, _num(_first(raw, 'sourceStart', 'source_start'), 0.0))
            desired_span = (end - start) * speed
            source_end = _num(_first(raw, 'sourceEnd', 'source_end'), source_start + desired_span)
            if source_end <= source_start:
                source_end = source_start + desired_span
            source_span = min(desired_span, source_end - source_start)
            if source_span <= 0:
                source_span = desired_span
            keyframes = []
            for kf in raw.get('keyframes') or []:
                if isinstance(kf, dict):
                    keyframes.append(kf)
            clips.append(PreparedClip(
                raw=raw,
                track_id=track_id or str(raw.get('track') or ''),
                track_kind=track_kind,
                track_index=track_index,
                clip_index=clip_index,
                type=str(raw.get('type') or 'video').lower(),
                start=start,
                end=end,
                source_start=source_start,
                source_end=source_end,
                source_span=max(0.01, source_span),
                speed=speed,
                volume=_clamp(_num(_first(raw, 'volume'), 1.0), 0.0, 4.0),
                x=_num(raw.get('x'), 0.0),
                y=_num(raw.get('y'), 0.0),
                scale=_clamp(_num(raw.get('scale'), 1.0), 0.01, 16.0),
                opacity=_clamp(_num(raw.get('opacity'), 1.0), 0.0, 1.0),
                rotation=_num(raw.get('rotation'), 0.0),
                filter_name=str(raw.get('filter') or 'none'),
                filter_intensity=_clamp(_num(_first(raw, 'filterIntensity', 'filter_intensity'), 100.0), 0.0, 100.0),
                brightness=_clamp(_num(raw.get('brightness'), 0.0), -100.0, 100.0),
                contrast_adj=_clamp(_num(raw.get('contrast'), 0.0), -100.0, 100.0),
                saturation_adj=_clamp(_num(raw.get('saturation'), 0.0), -100.0, 100.0),
                lift=_clamp(_num(raw.get('lift'), 0.0), -100.0, 100.0),
                gamma_wheel=_clamp(_num(raw.get('gamma'), 0.0), -100.0, 100.0),
                gain_wheel=_clamp(_num(raw.get('gain'), 0.0), -100.0, 100.0),
                temperature=_clamp(_num(raw.get('temperature'), 0.0), -100.0, 100.0),
                transition=str(raw.get('transition') or 'cut').lower(),
                transition_duration=max(0.0, _num(_first(raw, 'transitionDuration', 'transition_duration'), 0.5)),
                fade_in=max(0.0, _num(_first(raw, 'fadeIn', 'fade_in'), 0.0)),
                fade_out=max(0.0, _num(_first(raw, 'fadeOut', 'fade_out'), 0.0)),
                chroma_key=bool(_first(raw, 'chromaKey', 'chroma_key')),
                chroma_color=str(_first(raw, 'chromaColor', 'chroma_color') or '#00ff00'),
                chroma_similarity=_clamp(_num(_first(raw, 'chromaSimilarity', 'chroma_similarity'), 0.35), 0.02, 1.0),
                track_muted=bool(track.get('muted')),
                track_solo=bool(track.get('solo')),
                track_hidden=bool(track.get('hidden')),
                text_animation=str(_first(raw, 'textAnimation', 'text_animation') or 'none').lower(),
                text_animation_duration=max(0.05, _num(_first(raw, 'textAnimationDuration', 'text_animation_duration'), 0.6)),
                keyframes=keyframes,
            ))
    return clips


def _canvas_dimensions(job, edl: dict) -> tuple[int, int]:
    resolution = str(getattr(job, 'resolution', '') or '1080p').lower()
    height = 2160 if ('2160' in resolution or '4k' in resolution) else 540 if '540' in resolution else 720 if '720' in resolution else 1080
    aspect = str(getattr(job, 'aspect_ratio', '') or edl.get('aspect_ratio') or '16:9')
    if aspect == '9:16':
        return _even(height * 9 / 16), height
    if aspect == '1:1':
        return height, height
    if aspect == '16:9':
        return _even(height * 16 / 9), height
    width = int(_num(edl.get('width'), 0) or _num(getattr(job.project, 'width', 0), 1920))
    height_value = int(_num(edl.get('height'), 0) or _num(getattr(job.project, 'height', 0), 1080))
    return _even(max(2, width)), _even(max(2, height_value))


def _timeline_duration(job, edl: dict, clips: Iterable[PreparedClip]) -> float:
    computed = max([float(c.end) for c in clips] + [0.0])
    declared = _num(edl.get('duration_seconds'), 0.0)
    return max(0.1, computed, declared)


# ---------------------------------------------------------------------------
# Asset resolution / download / probing
# ---------------------------------------------------------------------------

def _resolve_assets(owner, clips: list[PreparedClip]) -> None:
    ids: list[str] = []
    keys: list[str] = []
    for clip in clips:
        if clip.type in ('text', 'caption', 'sticker'):
            continue
        asset_id = str(_first(clip.raw, 'assetId', 'asset_id') or '').strip()
        storage_key = str(_first(clip.raw, 'storageKey', 'storage_key') or '').strip()
        if asset_id:
            ids.append(asset_id)
        if storage_key:
            keys.append(storage_key)
    query = Q()
    if ids:
        query |= Q(id__in=ids)
    if keys:
        query |= Q(storage_key__in=keys)
    assets = list(Asset.objects.filter(owner=owner).filter(query)) if (ids or keys) else []
    by_id = {str(a.id): a for a in assets}
    by_key = {a.storage_key: a for a in assets if a.storage_key}

    for clip in clips:
        if clip.type in ('text', 'caption', 'sticker'):
            continue
        asset_id = str(_first(clip.raw, 'assetId', 'asset_id') or '').strip()
        storage_key = str(_first(clip.raw, 'storageKey', 'storage_key') or '').strip()
        by_ref = by_id.get(asset_id) if asset_id else None
        by_stored_key = by_key.get(storage_key) if storage_key else None
        if asset_id and by_ref is None:
            raise RuntimeError(f'Clip "{clip.raw.get("name") or clip.type}" references a missing media asset.')
        if storage_key and by_stored_key is None and by_ref is None:
            raise RuntimeError(f'Clip "{clip.raw.get("name") or clip.type}" references media that is not available to this account.')
        if by_ref is not None and by_stored_key is not None and by_ref.id != by_stored_key.id:
            raise RuntimeError('A clip references two different media assets. Re-save the project and try rendering again.')
        asset = by_ref or by_stored_key
        if asset is None:
            raise RuntimeError(f'Clip "{clip.raw.get("name") or clip.type}" has no media asset.')
        if not asset.storage_key:
            raise RuntimeError(f'Asset "{asset.name}" has no stored file.')
        clip.asset = asset


def _safe_suffix(asset: Asset) -> str:
    for candidate in (asset.storage_key, asset.name):
        suffix = Path(str(candidate)).suffix.lower()
        if re.fullmatch(r'\.[a-z0-9]{1,10}', suffix):
            return suffix
    ext = {'video': '.mp4', 'image': '.png', 'audio': '.mp3'}.get(asset.type, '.bin')
    return ext


def _download_assets(clips: list[PreparedClip], tmpdir: str, on_progress: Optional[ProgressCallback]) -> None:
    unique: dict[str, Asset] = {}
    for clip in clips:
        if clip.asset is not None:
            unique[str(clip.asset.id)] = clip.asset
    paths: dict[str, str] = {}
    assets = list(unique.values())
    for index, asset in enumerate(sorted(assets, key=lambda a: str(a.id))):
        dest = os.path.join(tmpdir, f'input_{index}{_safe_suffix(asset)}')
        download_to_path(asset.storage_key, dest)
        paths[str(asset.id)] = dest
        if on_progress and assets:
            on_progress(3 + int(9 * (index + 1) / len(assets)))
    for clip in clips:
        if clip.asset is not None:
            clip.local_path = paths[str(clip.asset.id)]


def _probe_media(path: str) -> dict:
    try:
        proc = subprocess.run(
            ['ffprobe', '-v', 'error', '-show_streams', '-show_format', '-of', 'json', path],
            capture_output=True, text=True, timeout=120,
        )
        if proc.returncode == 0:
            return json.loads(proc.stdout or '{}')
    except Exception:
        pass
    return {}


def _probe_clip(clip: PreparedClip) -> None:
    if not clip.local_path:
        return
    probe = _probe_media(clip.local_path)
    streams = probe.get('streams') or []
    video = next((
        s for s in streams
        if s.get('codec_type') == 'video' and int(s.get('disposition', {}).get('attached_pic', 0) or 0) != 1
    ), None)
    clip.has_audio = any(s.get('codec_type') == 'audio' for s in streams)
    if video is not None:
        width = int(video.get('width') or 0)
        height = int(video.get('height') or 0)
        rotation = 0
        for side in video.get('side_data_list') or []:
            if isinstance(side, dict) and side.get('rotation') is not None:
                rotation = abs(int(_num(side.get('rotation'), 0)) % 180)
                break
        if rotation == 90 and width and height:
            width, height = height, width
        clip.natural_width = width
        clip.natural_height = height
    if clip.asset is not None:
        clip.natural_width = clip.natural_width or int(clip.asset.width or 0)
        clip.natural_height = clip.natural_height or int(clip.asset.height or 0)


# ---------------------------------------------------------------------------
# Keyframes, filters and transforms
# ---------------------------------------------------------------------------

def _keyframe_points_absolute(clip: PreparedClip, field_name: str) -> list[tuple[float, float]]:
    points: dict[float, float] = {}
    for kf in clip.keyframes:
        if kf.get(field_name) is None:
            continue
        t = clip.start + max(0.0, _num(kf.get('t'), 0.0))
        points[t] = _num(kf.get(field_name))
    return sorted(points.items())


def _keyframe_points_local(clip: PreparedClip, field_name: str) -> list[tuple[float, float]]:
    points: dict[float, float] = {}
    for kf in clip.keyframes:
        if kf.get(field_name) is None:
            continue
        points[max(0.0, _num(kf.get('t'), 0.0))] = _num(kf.get(field_name))
    return sorted(points.items())


def _interp_expression(points: list[tuple[float, float]], base: float) -> str:
    """Piecewise-linear FFmpeg expression matching the browser's keyframe logic."""
    if not points:
        return _fmt(base)
    if len(points) == 1:
        return _fmt(points[0][1])
    expr = _fmt(points[-1][1])
    for (t0, v0), (t1, v1) in reversed(list(zip(points, points[1:]))):
        span = max(0.0001, t1 - t0)
        expr = f"if(lt(t,{_fmt(t0)}),{_fmt(v0)},if(lt(t,{_fmt(t1)}),{_fmt(v0)}+({_fmt(v1 - v0)})*(t-{_fmt(t0)})/{_fmt(span)},{expr}))"
    return expr


def _value_at(points: list[tuple[float, float]], base: float, t: float) -> float:
    if not points:
        return base
    if t <= points[0][0]:
        return points[0][1]
    if t >= points[-1][0]:
        return points[-1][1]
    for (t0, v0), (t1, v1) in zip(points, points[1:]):
        if t0 <= t <= t1:
            span = max(0.0001, t1 - t0)
            return v0 + (v1 - v0) * ((t - t0) / span)
    return base


def _sepia_filter(amount: float) -> str:
    """Sepia via colorchannelmixer matrix (newer FFmpeg has no sepia filter)."""
    t = _clamp(float(amount), 0.0, 1.0)
    # Blend identity with the classic sepia matrix by t.
    def mix(sepia_v: float) -> float:
        return (1.0 - t) + t * sepia_v
    return (
        "colorchannelmixer="
        f"rr={mix(0.393):.4f}:rg={t * 0.769:.4f}:rb={t * 0.189:.4f}:"
        f"gr={t * 0.349:.4f}:gg={mix(0.686):.4f}:gb={t * 0.168:.4f}:"
        f"br={t * 0.272:.4f}:bg={t * 0.534:.4f}:bb={mix(0.131):.4f}"
    )


def _color_filters(name: str, intensity: float) -> list[str]:
    amount = _clamp(intensity, 0.0, 100.0) / 100.0
    key = str(name or 'none').strip().lower()
    if key == 'cinematic':
        return [f"eq=contrast={1 + 0.2 * amount:.4f}:brightness={-0.05 * amount:.4f}:saturation={1 - 0.1 * amount:.4f}"]
    if key == 'warm':
        return [_sepia_filter(0.25 * amount), f"eq=saturation={1 + 0.2 * amount:.4f}:brightness={0.03 * amount:.4f}"]
    if key == 'cool':
        return [f"eq=saturation={1 - 0.05 * amount:.4f}:brightness={0.02 * amount:.4f}", f"hue=h={-15 * amount:.4f}"]
    if key == 'vintage':
        return [_sepia_filter(0.45 * amount), f"eq=contrast={1 + 0.05 * amount:.4f}:saturation={1 - 0.2 * amount:.4f}"]
    if key in ('black & white', 'black-and-white', 'bw', 'b&w'):
        return ['hue=s=0', f"eq=contrast={1 + 0.1 * amount:.4f}"]
    if key == 'vivid':
        return [f"eq=saturation={1 + 0.5 * amount:.4f}"]
    if key == 'contrast':
        return [f"eq=contrast={1 + 0.35 * amount:.4f}:saturation={1 + 0.05 * amount:.4f}"]
    if key == 'golden':
        return [_sepia_filter(0.35 * amount), f"eq=saturation={1 + 0.25 * amount:.4f}:brightness={0.08 * amount:.4f}"]
    if key == 'noir':
        return ['hue=s=0', f"eq=contrast={1 + 0.45 * amount:.4f}:brightness={-0.08 * amount:.4f}"]
    if key == 'pastel':
        return [f"eq=saturation={1 - 0.35 * amount:.4f}:brightness={0.12 * amount:.4f}:contrast={1 - 0.1 * amount:.4f}"]
    if key == 'cyberpunk':
        return [f"eq=saturation={1 + 0.6 * amount:.4f}:contrast={1 + 0.15 * amount:.4f}", f"hue=h={20 * amount:.4f}"]
    if key == 'dreamy':
        return [f"eq=brightness={0.15 * amount:.4f}:contrast={1 - 0.18 * amount:.4f}:saturation={1 + 0.1 * amount:.4f}"]
    if key == 'retro':
        return [_sepia_filter(0.3 * amount), f"hue=h={-25 * amount:.4f}", f"eq=saturation={1 - 0.15 * amount:.4f}"]
    if key == 'mono':
        return ['hue=s=0']
    if key == 'sharpen':
        return [f"eq=contrast={1 + 0.25 * amount:.4f}:brightness={0.03 * amount:.4f}:saturation={1 + 0.1 * amount:.4f}", f"unsharp=5:5:{0.8 * amount:.4f}:5:5:0.0"]
    return []


def _adjustment_filter(clip) -> list[str]:
    b0 = float(getattr(clip, 'brightness', 0.0) or 0.0)
    c0 = float(getattr(clip, 'contrast_adj', 0.0) or 0.0)
    s0 = float(getattr(clip, 'saturation_adj', 0.0) or 0.0)
    lift = float(getattr(clip, 'lift', 0.0) or 0.0)
    gamma_w = float(getattr(clip, 'gamma_wheel', 0.0) or 0.0)
    gain_w = float(getattr(clip, 'gain_wheel', 0.0) or 0.0)
    temp = float(getattr(clip, 'temperature', 0.0) or 0.0)
    # Same wheel combination as the browser renderer (renderUtils).
    b = b0 + lift * 0.5 + gain_w * 0.2
    c = c0 - gamma_w * 0.35 + gain_w * 0.1
    s = s0 + gain_w * 0.3
    out: list[str] = []
    if b or c or s:
        out.append(f"eq=brightness={b / 100:.4f}:contrast={1 + c / 100:.4f}:saturation={1 + s / 100:.4f}")
    if temp > 0:
        out.append(_sepia_filter(temp * 0.004))
        out.append(f"eq=saturation={1 + temp * 0.002:.4f}")
    elif temp < 0:
        out.append(f"hue=h={temp * 0.15:.4f}")
        out.append(f"eq=saturation={1 + temp * 0.001:.4f}")
    return out


def _fit_dimensions(src_w: int, src_h: int, canvas_w: int, canvas_h: int, fit_to_canvas: bool = True) -> tuple[int, int]:
    if fit_to_canvas:
        if src_w <= 0 or src_h <= 0:
            return canvas_w, canvas_h
        ratio = min(canvas_w / src_w, canvas_h / src_h)
        return _even(src_w * ratio), _even(src_h * ratio)
    if src_w <= 0 or src_h <= 0:
        return canvas_w, canvas_h
    return _even(src_w), _even(src_h)


def _visual_chain(clip: PreparedClip, label: str, canvas_w: int, canvas_h: int, fps: int, fit_to_canvas: bool) -> str:
    filters: list[str] = []
    if clip.type == 'video':
        filters.append(f"trim=duration={clip.source_span:.3f}")
        filters.append(f"setpts=(PTS-STARTPTS)/{_fmt(clip.speed)}+{_fmt(clip.start)}/TB")
    else:
        filters.append(f"setpts=PTS-STARTPTS+{_fmt(clip.start)}/TB")
    filters.append(f"fps={fps}")
    fit_w, fit_h = _fit_dimensions(clip.natural_width, clip.natural_height, canvas_w, canvas_h, fit_to_canvas)
    filters.append(f"scale={fit_w}:{fit_h}:flags=lanczos")
    filters.append('setsar=1')
    filters.extend(_color_filters(clip.filter_name, clip.filter_intensity))
    filters.extend(_adjustment_filter(clip))
    if clip.chroma_key:
        # FFmpeg chromakey (masks are browser-only for now; speed-ramp
        # presets use the constant base speed on the server).
        color = str(clip.chroma_color or '#00ff00').lstrip('#')
        filters.append(f"chromakey=color=0x{color}:similarity={_fmt(clip.chroma_similarity)}:blend=0.12")

    # Rotate BEFORE any keyframed scale: a per-frame size change downstream
    # of rotate makes FFmpeg abort ("Frame size changed without filter graph
    # reinitialization"). A constant 0-degree rotation is skipped entirely
    # (keyframe snapshots always carry a rotation value, usually 0).
    rotation_points = _keyframe_points_absolute(clip, 'rotation')
    rotation_is_noop = abs(clip.rotation) < 0.001 and all(abs(v) < 0.001 for _, v in rotation_points)
    if not rotation_is_noop:
        rotation_expr = _interp_expression(rotation_points, clip.rotation) if rotation_points else None
        angle = f"({rotation_expr})*PI/180" if rotation_expr is not None else f"{_fmt(clip.rotation)}*PI/180"
        filters.append(f"rotate=angle='{angle}':ow=iw:oh=ih:c=black@0.0")

    scale_points = _keyframe_points_absolute(clip, 'scale')
    if scale_points and not all(abs(v - clip.scale) < 0.0001 for _, v in scale_points):
        expr = _interp_expression(scale_points, clip.scale)
        filters.append(f"scale=w='trunc(iw*({expr})/2)*2':h='trunc(ih*({expr})/2)*2':flags=lanczos:eval=frame")
    elif abs(clip.scale - 1.0) > 0.0001:
        filters.append(f"scale=w='trunc(iw*{_fmt(clip.scale)}/2)*2':h='trunc(ih*{_fmt(clip.scale)}/2)*2':flags=lanczos")

    filters.append('format=rgba')
    opacity_points = _keyframe_points_absolute(clip, 'opacity')
    opacity = _clamp(_value_at(opacity_points, clip.opacity, clip.start), 0.0, 1.0)
    if opacity < 0.9999:
        filters.append(f"colorchannelmixer=aa={_fmt(opacity)}")

    duration = clip.transition_duration
    if clip.transition not in ('', 'none', 'cut') and duration > 0.001:
        edge = min(duration, clip.duration / 2.0)
        if edge > 0.001:
            filters.append(f"fade=t=in:st={_fmt(clip.start)}:d={_fmt(edge)}:alpha=1")
            filters.append(f"fade=t=out:st={_fmt(max(clip.start, clip.end - edge))}:d={_fmt(edge)}:alpha=1")
    elif clip.type in ('text', 'caption', 'sticker') and clip.text_animation not in ('', 'none', 'typewriter'):
        # Server approximation of entrance animations: fade the text segment
        # in over its animation duration (pop/bounce/slide also scale-move in
        # the browser renderer; the server fade keeps timing honest).
        adur = max(0.05, min(clip.text_animation_duration, clip.duration / 2.0))
        filters.append(f"fade=t=in:st={_fmt(clip.start)}:d={_fmt(adur)}:alpha=1")

    return f"[{clip.input_index}:v]{','.join(filters)}[{label}]"


def _overlay_expression(clip: PreparedClip, axis: str, canvas_w: int, canvas_h: int) -> str:
    base = clip.x if axis == 'x' else clip.y
    points = _keyframe_points_absolute(clip, axis)
    offset = _interp_expression(points, base) if points else _fmt(base)
    if axis == 'x':
        return f"(main_w-overlay_w)/2+({offset})"
    return f"(main_h-overlay_h)/2+({offset})"


def _atempo_chain(speed: float) -> str:
    factors: list[float] = []
    remaining = _clamp(speed, 0.05, 16.0)
    while remaining > 2.0:
        factors.append(2.0)
        remaining /= 2.0
    while remaining < 0.5:
        factors.append(0.5)
        remaining /= 0.5
    factors.append(remaining)
    return ''.join(f"atempo={_fmt(f)}," for f in factors)


def _audio_chain(clip: PreparedClip, label: str) -> str:
    filters = [
        f"atrim=duration={clip.source_span:.3f}",
        'asetpts=PTS-STARTPTS',
        _atempo_chain(clip.speed).rstrip(','),
        f"atrim=duration={clip.duration:.3f}",
        'asetpts=PTS-STARTPTS',
        f"volume={_fmt(clip.volume)}",
        *([f"afade=t=in:st=0:d={_fmt(min(clip.fade_in, clip.duration))}"] if clip.fade_in > 0 else []),
        *([f"afade=t=out:st={_fmt(max(0.0, clip.duration - clip.fade_out))}:d={_fmt(min(clip.fade_out, clip.duration))}"] if clip.fade_out > 0 else []),
        f"adelay={int(round(clip.start * 1000))}|{int(round(clip.start * 1000))}",
        'aresample=44100',
        'aformat=sample_fmts=fltp:channel_layouts=stereo',
    ]
    return f"[{clip.input_index}:a]{','.join(f for f in filters if f)}[{label}]"


# ---------------------------------------------------------------------------
# Text / caption / sticker images (Pillow, already a project dependency)
# ---------------------------------------------------------------------------

_FONT_DIRS = [
    '/usr/share/fonts', '/usr/local/share/fonts', '/System/Library/Fonts',
    os.path.expanduser('~/Library/Fonts'), r'C:\Windows\Fonts',
]


def _font_file(family: str) -> Optional[str]:
    wanted = re.sub(r'[^a-z0-9]', '', str(family or '').lower())
    candidates: list[str] = []
    for root in _FONT_DIRS:
        if not os.path.isdir(root):
            continue
        for dirpath, _dirs, files in os.walk(root):
            for name in files:
                if name.lower().endswith(('.ttf', '.otf')):
                    candidates.append(os.path.join(dirpath, name))
    if not candidates:
        return None

    def score(path: str) -> int:
        name = os.path.basename(path).lower()
        squashed = re.sub(r'[^a-z0-9]', '', name)
        value = 0
        if wanted and wanted in squashed:
            value += 100
        if 'bold' in name:
            value += 10
        if 'dejavu' in name or 'liberation' in name or 'arial' in name:
            value += 20
        if 'noto' in name or 'inter' in name:
            value += 5
        return value

    best = max(candidates, key=score)
    return best if score(best) > 0 else None


def _load_font(family: str, size: int):
    from PIL import ImageFont

    path = _font_file(family)
    if path:
        try:
            return ImageFont.truetype(path, size=max(8, int(size)))
        except Exception:
            pass
    try:
        return ImageFont.load_default(size=max(8, int(size)))
    except Exception:
        return ImageFont.load_default()


def _make_text_image(clip: PreparedClip, edl: dict, canvas_w: int, canvas_h: int, tmpdir: str, index: int) -> Optional[str]:
    from PIL import Image, ImageDraw

    text = str(clip.raw.get('text') or '')
    lines = [line.rstrip() for line in text.splitlines()]
    if not any(line.strip() for line in lines):
        return None
    source_w = _num(edl.get('width'), 0) or (1080 if edl.get('aspect_ratio') == '9:16' else 1920)
    scale = canvas_w / max(1.0, source_w)
    font_size = int(_clamp(_num(clip.raw.get('fontSize') or clip.raw.get('font_size'), 48) * scale, 8, canvas_h))
    default_family = 'Inter' if clip.type != 'caption' else 'Arial'
    font = _load_font(str(clip.raw.get('fontFamily') or clip.raw.get('font_family') or default_family), font_size)
    fg = _parse_color(clip.raw.get('color'), (245, 245, 245, 255))
    bg = _parse_color(clip.raw.get('background'), (0, 0, 0, 0))

    measure = Image.new('RGBA', (8, 8), (0, 0, 0, 0))
    draw = ImageDraw.Draw(measure)
    boxes = [draw.textbbox((0, 0), line or ' ', font=font) for line in lines]
    widths = [box[2] - box[0] for box in boxes]
    heights = [box[3] - box[1] for box in boxes]
    pad_x = max(8, int(round(18 * scale)))
    pad_y = max(5, int(round(10 * scale)))
    gap = max(2, int(round(font_size * 0.12)))
    width = max(2, max(widths) + pad_x * 2)
    height = max(2, sum(heights) + gap * max(0, len(lines) - 1) + pad_y * 2)
    image = Image.new('RGBA', (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    if bg[3] > 0:
        draw.rounded_rectangle(
            (0, 0, width - 1, height - 1),
            radius=max(0, min(int(round(8 * scale)), width // 2, height // 2)),
            fill=bg,
        )
    y = pad_y
    for line, box, line_h in zip(lines, boxes, heights):
        x = (width - (box[2] - box[0])) / 2 - box[0]
        draw.text((x, y - box[1]), line, font=font, fill=fg)
        y += line_h + gap
    path = os.path.join(tmpdir, f'text_{index}.png')
    image.save(path)
    return path


# ---------------------------------------------------------------------------
# Graph / command construction
# ---------------------------------------------------------------------------

@dataclass
class RenderPlan:
    command: list[str]
    duration: float
    width: int
    height: int
    visual_clip_count: int
    audio_clip_count: int


def _visual_clips_in_order(clips: list[PreparedClip]) -> list[PreparedClip]:
    visual = [c for c in clips if c.type != 'audio' and not c.track_hidden]
    # EDL track list is top-to-bottom (V2 then V1); composite bottom-to-top.
    visual.sort(key=lambda c: (-c.track_index, c.start, c.clip_index))
    return visual


def _prepare_text_clips(clips: list[PreparedClip], edl: dict, canvas_w: int, canvas_h: int, tmpdir: str) -> None:
    text_clips = sorted(
        [c for c in clips if c.type in ('text', 'caption', 'sticker')],
        key=lambda c: (c.track_index, c.start, c.clip_index),
    )
    for index, clip in enumerate(text_clips):
        path = _make_text_image(clip, edl, canvas_w, canvas_h, tmpdir, index)
        if path:
            clip.text_path = path
            from PIL import Image
            with Image.open(path) as image:
                clip.natural_width, clip.natural_height = image.size


def build_render_plan(job, edl: dict, clips: list[PreparedClip], canvas_w: int, canvas_h: int, duration: float, fps: int, tmpdir: str) -> RenderPlan:
    _prepare_text_clips(clips, edl, canvas_w, canvas_h, tmpdir)

    inputs: list[str] = []
    visual = _visual_clips_in_order(clips)
    audio_clips: list[PreparedClip] = []

    for clip in visual:
        if clip.type == 'video':
            if clip.asset is None or not clip.local_path:
                raise RuntimeError(f'Video clip "{clip.raw.get("name") or clip.type}" has no media file.')
            if clip.natural_width <= 0:
                raise RuntimeError(f'Video clip "{clip.raw.get("name") or clip.type}" has no visible video stream.')
            clip.input_index = None  # assigned below in input order
        elif clip.type == 'image':
            if clip.asset is None or not clip.local_path:
                raise RuntimeError(f'Image clip "{clip.raw.get("name") or clip.type}" has no media file.')
        elif clip.type in ('text', 'caption', 'sticker'):
            if not clip.text_path:
                continue
        else:
            continue

    # Assign FFmpeg input indices by counting actual -i flags, so repeated
    # files (the same asset used by several clips) stay unambiguous.
    input_count = 0

    def append_input(prefix: list[str], path: str) -> int:
        nonlocal input_count
        inputs.extend(prefix + ['-i', path])
        index = input_count
        input_count += 1
        return index

    visual_inputs: list[PreparedClip] = []
    for clip in visual:
        if clip.type == 'video':
            clip.input_index = append_input(['-ss', _fmt(clip.source_start), '-t', _fmt(clip.source_span)], clip.local_path)
            visual_inputs.append(clip)
            if clip.has_audio and not clip.track_muted:
                audio_clips.append(clip)
        elif clip.type == 'image':
            clip.input_index = append_input(['-loop', '1', '-framerate', str(fps), '-t', _fmt(clip.duration)], clip.local_path)
            visual_inputs.append(clip)
        elif clip.type in ('text', 'caption', 'sticker') and clip.text_path:
            clip.input_index = append_input(['-loop', '1', '-framerate', str(fps), '-t', _fmt(clip.duration)], clip.text_path)
            visual_inputs.append(clip)

    audio_only = [c for c in clips if c.type == 'audio']
    audio_only.sort(key=lambda c: (c.start, c.track_index, c.clip_index))
    for clip in audio_only:
        if clip.asset is None or not clip.local_path:
            raise RuntimeError(f'Audio clip "{clip.raw.get("name") or clip.type}" has no media file.')
        if not clip.has_audio:
            raise RuntimeError(f'Audio clip "{clip.raw.get("name") or clip.type}" has no audio stream.')
        clip.input_index = append_input(['-ss', _fmt(clip.source_start), '-t', _fmt(clip.source_span)], clip.local_path)
        solo_audio_tracks = {c.track_id for c in audio_only if c.track_solo}
        if not clip.track_muted and not (solo_audio_tracks and clip.track_id not in solo_audio_tracks):
            audio_clips.append(clip)

    background = _ffmpeg_color(edl.get('background'), '0x000000')
    filters: list[str] = [
        f"color=c={background}:s={canvas_w}x{canvas_h}:r={fps}:d={_fmt(duration)}[vbase0]",
        # anullsrc is unbounded; trim it to the timeline so amix has a finite bed.
        f"anullsrc=channel_layout=stereo:sample_rate=44100,atrim=duration={_fmt(duration)},asetpts=PTS-STARTPTS[asilent]",
    ]
    current = 'vbase0'
    for index, clip in enumerate(visual_inputs):
        label = f'vclip{index}'
        fit_to_canvas = clip.type in ('video', 'image')
        filters.append(_visual_chain(clip, label, canvas_w, canvas_h, fps, fit_to_canvas))
        next_label = f'vmix{index}'
        x_expr = _overlay_expression(clip, 'x', canvas_w, canvas_h)
        y_expr = _overlay_expression(clip, 'y', canvas_w, canvas_h)
        end_guard = max(clip.start, clip.end - 0.001)
        filters.append(
            f"[{current}][{label}]overlay=x='{x_expr}':y='{y_expr}':"
            f"enable='between(t,{_fmt(clip.start)},{_fmt(end_guard)})':eof_action=pass[{next_label}]"
        )
        current = next_label

    # VFX overlay clips: approximated as timed filters on the composite
    # (browser export renders the full procedural versions; the server keeps
    # grain/vignette/spotlight/light-leak timing honest, particles are
    # browser-only for now).
    effect_clips = sorted(
        [c for c in clips if c.type == 'effect'],
        key=lambda c: (c.start, c.track_index, c.clip_index),
    )
    for ei, ec in enumerate(effect_clips):
        ename = str(_first(ec.raw, 'effectName', 'effect_name') or '').lower()
        enable = f"between(t,{_fmt(ec.start)},{_fmt(max(ec.start, ec.end - 0.001))})"
        filt = None
        if ename == 'grain':
            filt = f"noise=alls={int(18 * ec.opacity) + 1}:allf=t:enable='{enable}'"
        elif ename == 'vignette':
            filt = f"vignette=angle=PI/4:enable='{enable}'"
        elif ename == 'spotlight':
            filt = f"vignette=angle=PI/3:enable='{enable}'"
        elif ename == 'light-leak':
            filt = f"colorbalance=rs=0.22:gs=0.04:bs=-0.14:enable='{enable}'"
        if filt:
            next_label = f'veff{ei}'
            filters.append(f"[{current}]{filt}[{next_label}]")
            current = next_label

    audio_labels = ['asilent']
    for index, clip in enumerate(audio_clips):
        label = f'aclip{index}'
        filters.append(_audio_chain(clip, label))
        audio_labels.append(label)
    if len(audio_labels) == 1:
        filters.append('[asilent]anull[aout]')
    else:
        joined = ''.join(f'[{label}]' for label in audio_labels)
        filters.append(f"{joined}amix=inputs={len(audio_labels)}:duration=longest:dropout_transition=0:normalize=0[aout]")

    out_path = os.path.join(tmpdir, 'rendered.mp4')
    command = [
        'ffmpeg', '-y',
        *inputs,
        '-filter_complex', ';'.join(filters),
        '-map', f'[{current}]',
        '-map', '[aout]',
        '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '23',
        '-pix_fmt', 'yuv420p', '-r', str(fps),
        '-c:a', 'aac', '-b:a', '160k', '-ar', '44100', '-ac', '2',
        '-movflags', '+faststart',
        '-t', _fmt(duration),
        out_path,
    ]
    return RenderPlan(
        command=command,
        duration=duration,
        width=canvas_w,
        height=canvas_h,
        visual_clip_count=len(visual_inputs),
        audio_clip_count=len(audio_clips),
    )


# ---------------------------------------------------------------------------
# Execution with honest progress + cancellation
# ---------------------------------------------------------------------------

_TIME_RE = re.compile(r'time=(\d+):(\d+):(\d+(?:\.\d+)?)')
_OUT_TIME_MS_RE = re.compile(r'out_time_ms=(\d+)')


def _parse_progress_seconds(line: str) -> Optional[float]:
    m = _OUT_TIME_MS_RE.search(line)
    if m:
        return int(m.group(1)) / 1_000_000.0
    m = _TIME_RE.search(line)
    if m:
        return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    return None


def execute_ffmpeg(command: list[str], duration: float, on_progress: Optional[ProgressCallback], is_cancelled: Optional[CancelCallback]) -> None:
    proc = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, errors='replace', bufsize=1)
    tail: deque[str] = deque(maxlen=120)
    started = time.monotonic()
    last_report = 0.0
    last_pct = -1
    try:
        assert proc.stderr is not None
        for line in proc.stderr:
            tail.append(line.rstrip())
            now = time.monotonic()
            if now - last_report < 0.4:
                continue
            if is_cancelled and is_cancelled():
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                raise RenderCancelled('Render canceled by user.')
            last_report = now
            current = _parse_progress_seconds(line)
            if current is None or duration <= 0:
                continue
            pct = int(_clamp(10 + 82 * (current / duration), 10, 92))
            if pct != last_pct:
                last_pct = pct
                if on_progress:
                    on_progress(pct)
        return_code = proc.wait()
    except RenderCancelled:
        raise
    finally:
        if proc.poll() is None:
            proc.terminate()
    if is_cancelled and is_cancelled():
        raise RenderCancelled('Render canceled by user.')
    if return_code != 0:
        detail = '\n'.join(tail).strip()[-3000:]
        raise RuntimeError(detail or f'FFmpeg failed with exit code {return_code}.')
    _ = started


def probe_duration(path: str) -> float:
    probe = _probe_media(path)
    fmt = probe.get('format') or {}
    return _num(fmt.get('duration'), 0.0)


def render_edl(job, edl: dict, tmpdir: str, on_progress: Optional[ProgressCallback] = None, is_cancelled: Optional[CancelCallback] = None) -> tuple[str, int, int, float]:
    """Render one job's EDL. Returns (output_path, width, height, duration)."""
    if on_progress:
        on_progress(2)
    clips = _normalise_clips(edl)
    duration = _timeline_duration(job, edl, clips)
    canvas_w, canvas_h = _canvas_dimensions(job, edl)
    fps = int(_clamp(_num(edl.get('fps'), 30), 1, 60)) or 30

    _resolve_assets(job.owner, clips)
    _download_assets(clips, tmpdir, on_progress)
    if is_cancelled and is_cancelled():
        raise RenderCancelled('Render canceled by user.')
    for clip in clips:
        _probe_clip(clip)
        if clip.type == 'video' and clip.asset is not None and clip.natural_width <= 0:
            raise RuntimeError(f'Video clip "{clip.raw.get("name") or clip.type}" has no visible video stream.')

    if on_progress:
        on_progress(15)
    plan = build_render_plan(job, edl, clips, canvas_w, canvas_h, duration, fps, tmpdir)
    if is_cancelled and is_cancelled():
        raise RenderCancelled('Render canceled by user.')
    execute_ffmpeg(plan.command, plan.duration, on_progress, is_cancelled)
    out_path = os.path.join(tmpdir, 'rendered.mp4')
    if not os.path.exists(out_path) or os.path.getsize(out_path) == 0:
        raise RuntimeError('FFmpeg finished without producing an output file.')
    return out_path, plan.width, plan.height, probe_duration(out_path) or plan.duration
