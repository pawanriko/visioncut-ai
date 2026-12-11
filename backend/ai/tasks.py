from __future__ import annotations
import json
import os
import shutil
import subprocess
import tempfile
import math
from pathlib import Path
from typing import Any

from celery import shared_task
from django.utils import timezone

from accounts.models import AIProviderKey, UserProfile
from accounts.services import get_user_api_key
from projects.models import Project, Asset
from projects.storage import download_to_path, upload_fileobj
from .models import AutoCutJob
from .services import (
    transcribe_media, score_moments, detect_silence_intervals,
    build_caption_lines, make_vertical_reframe, burn_captions_and_encode,
)


@shared_task(bind=True, max_retries=1)
def run_autocut_job(self, job_id: str):
    try:
        job = AutoCutJob.objects.get(id=job_id)
    except AutoCutJob.DoesNotExist:
        return {'error': 'not found'}

    if job.state == AutoCutJob.STATE_CANCELED:
        return {'ok': False, 'canceled': True}

    job.state = AutoCutJob.STATE_RUNNING
    job.step = AutoCutJob.STEP_IMPORT
    job.progress_pct = 2
    job.eta_seconds = None
    job.error = ''
    job.save(update_fields=['state', 'step', 'progress_pct', 'eta_seconds', 'error', 'updated_at'])

    tmpdir = tempfile.mkdtemp(prefix='autocut_')
    try:
        asset = job.source_asset
        if not asset or not asset.storage_key:
            raise RuntimeError('Source video is missing.')
        src_path = os.path.join(tmpdir, 'source' + (Path(asset.name).suffix or '.mp4'))
        download_to_path(asset.storage_key, src_path)

        profile, _ = UserProfile.objects.get_or_create(user=job.owner)
        opts = job.options or {}
        trans_provider = (opts.get('transcription_provider') or profile.default_transcription_provider or AIProviderKey.PROVIDER_OPENAI).strip().lower()
        score_provider = (opts.get('scoring_provider') or profile.default_scoring_provider or AIProviderKey.PROVIDER_GEMINI).strip().lower()
        trans_key = get_user_api_key(job.owner, trans_provider)
        score_key = get_user_api_key(job.owner, score_provider)
        if not trans_key or not score_key:
            raise RuntimeError('Missing API key. Add your API key in Settings → AI Keys (transcription and moment scoring).')

        # 1) Transcribe
        _set(job, AutoCutJob.STEP_TRANSCRIBING, 10, 120)
        transcript = transcribe_media(src_path, provider=trans_provider, key_record=trans_key, options=opts)

        # 2) Score moments
        _set(job, AutoCutJob.STEP_SCORING, 40, 60)
        candidates = score_moments(transcript, provider=score_provider, key_record=score_key, options=opts)
        if not candidates:
            raise RuntimeError('No strong moments were found. Try a different video or adjust the source.')

        # 3) Cut + reframe + captions + silence removal
        _set(job, AutoCutJob.STEP_CUTTING, 55, max(30, 20 * len(candidates)))
        results = []
        for idx, cand in enumerate(candidates[:5], start=1):
            if AutoCutJob.objects.filter(id=job.id, state=AutoCutJob.STATE_CANCELED).exists():
                job.state = AutoCutJob.STATE_CANCELED
                job.save(update_fields=['state', 'updated_at'])
                return {'ok': False, 'canceled': True}
            _set(job, AutoCutJob.STEP_CUTTING, 55 + int(35 * (idx - 1) / max(1, len(candidates[:5]))), 20 * (len(candidates[:5]) - idx + 1))
            result = _render_candidate(job, src_path, transcript, cand, idx, tmpdir)
            results.append(result)

        job.result = {
            'candidates': results,
            'source_asset_id': str(asset.id),
            'transcript_language': transcript.get('language'),
        }
        job.state = AutoCutJob.STATE_DONE
        job.step = AutoCutJob.STEP_DONE
        job.progress_pct = 100
        job.eta_seconds = 0
        job.finished_like = True
        job.save()
        return {'ok': True, 'count': len(results)}
    except Exception as exc:
        job.state = AutoCutJob.STATE_FAILED
        job.error = str(exc)[:4000]
        job.save(update_fields=['state', 'error', 'updated_at'])
        return {'ok': False, 'error': job.error}
    finally:
        try:
            for root, dirs, files in os.walk(tmpdir, topdown=False):
                for name in files:
                    try: os.remove(os.path.join(root, name))
                    except Exception: pass
                for name in dirs:
                    try: os.rmdir(os.path.join(root, name))
                    except Exception: pass
            os.rmdir(tmpdir)
        except Exception:
            pass


def _set(job: AutoCutJob, step: str, pct: int, eta: int | None):
    # refresh cancel state
    job.refresh_from_db(fields=['state'])
    if job.state == AutoCutJob.STATE_CANCELED:
        return
    job.step = step
    job.progress_pct = max(0, min(99, int(pct)))
    job.eta_seconds = eta
    job.save(update_fields=['step', 'progress_pct', 'eta_seconds', 'updated_at'])


def _render_candidate(job: AutoCutJob, src_path: str, transcript: dict, cand: dict, idx: int, tmpdir: str) -> dict:
    start = float(cand.get('start', 0))
    end = float(cand.get('end', 0))
    if end <= start:
        raise RuntimeError('Invalid candidate segment.')
    duration = end - start
    if duration < 15:
        # pad a bit if too short (shouldn't happen, but be safe)
        end = start + 30.0
        duration = end - start

    seg_path = os.path.join(tmpdir, f'cand_{idx}_seg.mp4')
    # cut segment (fast seek then accurate)
    _run(['ffmpeg','-y','-ss',str(max(0,start)),'-to',str(end),'-i',src_path,'-c','copy','-avoid_negative_ts','make_zero',seg_path])
    if not os.path.exists(seg_path) or os.path.getsize(seg_path) == 0:
        _run(['ffmpeg','-y','-ss',str(max(0,start)),'-to',str(end),'-i',src_path,'-c:v','libx264','-preset','veryfast','-crf','23','-c:a','aac',seg_path])

    # silence removal inside segment
    clean_path = os.path.join(tmpdir, f'cand_{idx}_clean.mp4')
    silence_intervals = detect_silence_intervals(seg_path, transcript=transcript, seg_start=start, seg_end=end)
    keep_segments = None
    if silence_intervals:
        keep_segments = _cut_silences(seg_path, clean_path, silence_intervals, seg_start=start)
    else:
        clean_path = seg_path

    # reframe to 9:16 with face tracking
    vertical_path = os.path.join(tmpdir, f'cand_{idx}_vertical.mp4')
    make_vertical_reframe(clean_path, vertical_path, target_w=1080, target_h=1920)

    # captions (word-level subset)
    captioned_path = os.path.join(tmpdir, f'cand_{idx}_captioned.mp4')
    words = transcript.get('words') or []
    seg_words = _slice_words(words, start, end, keep_segments)
    srt_path = os.path.join(tmpdir, f'cand_{idx}.srt')
    _write_srt(seg_words, srt_path)
    burn_captions_and_encode(vertical_path, captioned_path, srt_path=srt_path if os.path.exists(srt_path) and os.path.getsize(srt_path)>0 else None)
    caption_lines = build_caption_lines(seg_words)

    # Upload the clean (pre-caption) vertical too: the candidate project edits
    # this file with real caption clips, while the burned-in render above is
    # the ready-to-publish asset.
    clean_key = f"autocut/{job.owner_id}/{job.project_id}/{job.id}/candidate_{idx}_clean.mp4"
    with open(vertical_path, 'rb') as f:
        upload_fileobj(f, clean_key, content_type='video/mp4')
    clean_asset = Asset.objects.create(
        owner=job.owner,
        project=job.project,
        type=Asset.TYPE_VIDEO,
        source=Asset.SOURCE_GENERATED,
        name=f"Short {idx} - {(cand.get('title') or 'Candidate')[:120]} (editable clean)",
        storage_key=clean_key,
        content_type='video/mp4',
        size_bytes=os.path.getsize(vertical_path),
        duration_seconds=_probe_duration(vertical_path) or duration,
        width=1080,
        height=1920,
        metadata={
            'kind': 'autocut_candidate_clean',
            'source_asset_id': str(job.source_asset_id),
            'start': start,
            'end': end,
            'score': cand.get('score'),
            'title': cand.get('title'),
        },
    )

    # upload output asset
    out_key = f"autocut/{job.owner_id}/{job.project_id}/{job.id}/candidate_{idx}.mp4"
    with open(captioned_path, 'rb') as f:
        upload_fileobj(f, out_key, content_type='video/mp4')
    out_size = os.path.getsize(captioned_path)

    # get duration
    out_duration = _probe_duration(captioned_path) or duration

    asset = Asset.objects.create(
        owner=job.owner,
        project=job.project,
        type=Asset.TYPE_VIDEO,
        source=Asset.SOURCE_GENERATED,
        name=f"Short {idx} - {(cand.get('title') or 'Candidate')[:120]}",
        storage_key=out_key,
        content_type='video/mp4',
        size_bytes=out_size,
        duration_seconds=out_duration,
        width=1080,
        height=1920,
        metadata={
            'kind': 'autocut_candidate',
            'source_asset_id': str(job.source_asset_id),
            'start': start,
            'end': end,
            'score': cand.get('score'),
            'title': cand.get('title'),
            'hashtags': cand.get('hashtags', []),
            'hook': cand.get('hook'),
            'clean_asset_id': str(clean_asset.id),
        }
    )
    clean_asset.metadata = {**(clean_asset.metadata or {}), 'rendered_asset_id': str(asset.id)}
    clean_asset.save(update_fields=['metadata', 'updated_at'])

    # create a project per candidate? better create a candidate EDL payload; also a derived project for "Open in editor"
    candidate_project = Project.objects.create(
        owner=job.owner,
        name=f"{(cand.get('title') or 'Short candidate')[:80]}",
        aspect_ratio=Project.ASPECT_9_16,
        width=1080,
        height=1920,
        duration_seconds=out_duration,
        edl=_candidate_edl(clean_asset, out_duration, cand, caption_lines),
    )
    # link both renders to the candidate project (clean editable + burned-in)
    asset.project = candidate_project
    asset.save(update_fields=['project'])
    clean_asset.project = candidate_project
    clean_asset.save(update_fields=['project'])

    return {
        'index': idx,
        'asset_id': str(asset.id),
        'clean_asset_id': str(clean_asset.id),
        'caption_count': len(caption_lines),
        'project_id': str(candidate_project.id),
        'start': start,
        'end': end,
        'duration_seconds': out_duration,
        'score': cand.get('score'),
        'title': cand.get('title') or f'Candidate {idx}',
        'hashtags': cand.get('hashtags') or [],
        'hook': cand.get('hook') or '',
    }


def _candidate_edl(asset: Asset, duration: float, cand: dict, caption_lines=()) -> dict:
    clip = {
        'id': f'clip_{asset.id}',
        'type': 'video',
        'asset_id': str(asset.id),
        'assetId': str(asset.id),
        'storage_key': asset.storage_key,
        'storageKey': asset.storage_key,
        'name': asset.name,
        'track': 'V1',
        'start': 0,
        'end': duration,
        'source_start': 0,
        'source_end': duration,
        'sourceStart': 0,
        'sourceEnd': duration,
        'speed': 1,
        'volume': 1,
        'filter': 'none',
        'filterIntensity': 100,
        'transition': 'cut',
        'transitionDuration': 0.5,
        'x': 0, 'y': 0, 'scale': 1, 'opacity': 1, 'rotation': 0,
    }
    caption_clips = []
    for i, line in enumerate(caption_lines or [], start=1):
        try:
            cap_start = max(0.0, float(line.get('start', 0)))
            cap_end = min(float(duration), float(line.get('end', cap_start)))
        except (TypeError, ValueError):
            continue
        if cap_end <= cap_start:
            continue
        caption_clips.append({
            'id': f'cap_{asset.id}_{i}',
            'type': 'caption',
            'track': 'V2',
            'name': f'Caption {i}',
            'start': round(cap_start, 3),
            'end': round(cap_end, 3),
            'sourceStart': 0,
            'sourceEnd': round(cap_end - cap_start, 3),
            'text': str(line.get('text') or ''),
            'fontFamily': 'Inter',
            'fontSize': 44,
            'color': '#ffffff',
            'background': 'rgba(0,0,0,0.65)',
            'x': 0, 'y': 300, 'scale': 1, 'opacity': 1, 'rotation': 0,
            'speed': 1, 'volume': 1,
            'filter': 'none',
            'filterIntensity': 100,
            'transition': 'cut',
            'transitionDuration': 0.5,
        })
    return {
        'version': 1,
        'aspect_ratio': '9:16',
        'width': 1080,
        'height': 1920,
        'fps': 30,
        'name': cand.get('title') or 'Short candidate',
        'duration_seconds': duration,
        'tracks': [
            {'id': 'V2', 'kind': 'video', 'label': 'Video 2 (overlays, stickers, text)', 'clips': caption_clips},
            {'id': 'V1', 'kind': 'video', 'label': 'Video 1 (main clips)', 'clips': [clip]},
            {'id': 'A1', 'kind': 'audio', 'label': 'Audio 1 (music, voiceover)', 'clips': []},
            {'id': 'A2', 'kind': 'audio', 'label': 'Audio 2 (SFX)', 'clips': []},
        ],
        'assets': [{
            'id': str(asset.id),
            'type': 'video',
            'name': asset.name,
            'storage_key': asset.storage_key,
            'duration_seconds': duration,
            'width': 1080,
            'height': 1920,
        }],
    }


def _run(cmd):
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout or 'ffmpeg failed')[-1500:])
    return proc


def _probe_duration(path: str) -> float:
    try:
        proc = subprocess.run(['ffprobe','-v','error','-show_entries','format=duration','-of','default=noprint_wrappers=1:nokey=1', path], capture_output=True, text=True)
        if proc.returncode == 0:
            return float((proc.stdout or '').strip())
    except Exception:
        pass
    return 0.0


def _map_time_through_keep_segments(t: float, keep_segments) -> float:
    """Map a segment-relative time to its position after silence removal."""
    if not keep_segments:
        return max(0.0, t)
    mapped = 0.0
    cursor = 0.0
    for seg_start, seg_end in keep_segments:
        if t <= seg_start:
            # Inside the removed stretch before this kept segment: clamp to
            # the boundary so surviving words keep a sane start time.
            return mapped
        if t < seg_end:
            return mapped + (t - seg_start)
        mapped += seg_end - seg_start
        cursor = seg_end
    return mapped + max(0.0, t - cursor)


def _slice_words(words, start, end, keep_segments=None):
    """Slice transcript words to a segment, remapping times after silence cuts.

    ``keep_segments`` are segment-relative [start, end] intervals that survive
    silence removal. A word that falls mostly inside a removed silence is
    dropped; a word straddling a cut keeps its largest surviving fragment.
    """
    out = []
    for w in words or []:
        try:
            ws = float(w.get('start', 0))
            we = float(w.get('end', ws))
        except (TypeError, ValueError):
            continue
        if we < start or ws > end:
            continue
        rel_start = max(0.0, ws - start)
        rel_end = min(float(end - start), we - start)
        if rel_end <= rel_start:
            continue
        if keep_segments:
            best = None
            for seg_start, seg_end in keep_segments:
                overlap_start = max(rel_start, seg_start)
                overlap_end = min(rel_end, seg_end)
                if overlap_end <= overlap_start:
                    continue
                length = overlap_end - overlap_start
                if best is None or length > best[0]:
                    best = (length, overlap_start, overlap_end)
            if best is None:
                continue
            _length, rel_start, rel_end = best
            mapped_start = _map_time_through_keep_segments(rel_start, keep_segments)
            mapped_end = _map_time_through_keep_segments(rel_end, keep_segments)
        else:
            mapped_start, mapped_end = rel_start, rel_end
        if mapped_end <= mapped_start:
            mapped_end = mapped_start + 0.3
        out.append({'start': mapped_start, 'end': mapped_end, 'word': w.get('word', '')})
    return out


def _write_srt(words, srt_path: str):
    if not words:
        return
    caption_lines = build_caption_lines(words)

    def fmt(t):
        ms = int(round(t * 1000))
        h = ms // 3600000; ms %= 3600000
        m = ms // 60000; ms %= 60000
        s = ms // 1000; ms %= 1000
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

    with open(srt_path, 'w', encoding='utf-8') as f:
        for i, (s,e,t) in enumerate(((c['start'], c['end'], c['text']) for c in caption_lines), start=1):
            if e <= s: e = s + 0.5
            f.write(f"{i}\n{fmt(s)} --> {fmt(e)}\n{t}\n\n")


def _cut_silences(src_path: str, out_path: str, intervals, seg_start=0.0):
    """Remove silent intervals (relative-to-segment seconds) using ffmpeg trim+concat.

    Returns the kept segment list actually written to ``out_path`` so callers
    can remap caption word timestamps onto the shortened timeline.
    """
    duration = _probe_duration(src_path)
    if duration <= 0:
        shutil.copyfile(src_path, out_path)
        return [(0.0, 0.0)]
    # normalize/merge
    cleaned = []
    for s,e in intervals:
        s = max(0.0, float(s)); e = min(duration, float(e))
        if e - s >= 0.3:
            cleaned.append((s,e))
    cleaned.sort()
    merged = []
    for s,e in cleaned:
        if not merged or s > merged[-1][1]:
            merged.append([s,e])
        else:
            merged[-1][1] = max(merged[-1][1], e)
    # keep = complement
    keep = []
    cur = 0.0
    pad = 0.12
    for s,e in merged:
        ks = cur
        ke = max(cur, s + pad)  # keep a bit of padding before silence
        if ke - ks >= 0.2:
            keep.append((ks, ke))
        cur = max(cur, e - pad)
    if duration - cur >= 0.2:
        keep.append((cur, duration))
    if not keep:
        shutil.copyfile(src_path, out_path)
        return [(0.0, duration)]
    # ffmpeg filter_complex
    v_parts = []
    a_parts = []
    filters = []
    for i,(s,e) in enumerate(keep):
        filters.append(f"[0:v]trim=start={s:.3f}:end={e:.3f},setpts=PTS-STARTPTS[v{i}]")
        filters.append(f"[0:a]atrim=start={s:.3f}:end={e:.3f},asetpts=PTS-STARTPTS[a{i}]")
        v_parts.append(f"[v{i}]")
        a_parts.append(f"[a{i}]")
    n = len(keep)
    filter_complex = ';'.join(filters) + f";{''.join(v_parts)}concat=n={n}:v=1:a=0[v];{''.join(a_parts)}concat=n={n}:v=0:a=1[a]"
    cmd = ['ffmpeg','-y','-i',src_path,'-filter_complex',filter_complex,'-map','[v]','-map','[a]','-c:v','libx264','-preset','veryfast','-crf','23','-c:a','aac',out_path]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0 or not os.path.exists(out_path) or os.path.getsize(out_path) == 0:
        # fallback: no silence cut (captions then stay on the original timing)
        shutil.copyfile(src_path, out_path)
        return [(0.0, duration)]
    return keep
