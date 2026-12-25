"""AI services: transcription (BYOK), moment scoring (BYOK), silence detection, reframe/captions.

All provider calls use the user's own API key. No secrets logged.
"""
from __future__ import annotations

import json
import math
import os
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import requests

from accounts.models import AIProviderKey
from accounts.urlguard import guarded_base_url


# ----------------------------- Transcription -----------------------------

def transcribe_media(src_path: str, *, provider: str, key_record: AIProviderKey, options: dict) -> dict:
    """Return {text, words:[{start,end,word}], language, segments}.

    Uses user's own key. Supports OpenAI gpt-4o(-mini)-transcribe (default) and
    OpenAI-compatible/custom endpoints. Chunks audio when file > 25MB.
    """
    api_key = key_record.get_key()
    model = (options.get('transcription_model') or key_record.model_name or '').strip()
    provider = (provider or '').lower()

    # Extract/compress audio for transcription to stay under 25MB per request
    audio_path = _extract_audio_for_transcription(src_path)
    chunks = _chunk_audio_if_needed(audio_path, max_bytes=24 * 1024 * 1024)

    all_words: list[dict] = []
    all_text: list[str] = []
    language = options.get('language') or ''
    offset = 0.0
    for chunk_path, chunk_offset, _chunk_dur in chunks:
        result = _transcribe_one_chunk(chunk_path, provider=provider, api_key=api_key, key_record=key_record, model=model, language=language)
        if not language and result.get('language'):
            language = result['language']
        text = (result.get('text') or '').strip()
        if text:
            all_text.append(text)
        words = result.get('words') or []
        for w in words:
            all_words.append({
                'start': float(w.get('start', 0)) + chunk_offset,
                'end': float(w.get('end', 0)) + chunk_offset,
                'word': str(w.get('word') or w.get('text') or '').strip(),
            })
        if not words and text:
            # No word timestamps available; approximate with segment duration
            dur = _probe_duration(chunk_path) or 0.0
            all_words.extend(_approx_words_from_text(text, chunk_offset, chunk_offset + dur))

    # cleanup temp audio chunks
    for p in {audio_path, *[c[0] for c in chunks]}:
        try:
            if p and os.path.exists(p) and os.path.basename(p).startswith('tx_'):
                os.remove(p)
        except Exception:
            pass

    all_words.sort(key=lambda x: x['start'])
    return {
        'text': ' '.join(all_text).strip(),
        'words': all_words,
        'language': language or 'en',
    }


def _extract_audio_for_transcription(src_path: str) -> str:
    fd, out = tempfile.mkstemp(prefix='tx_audio_', suffix='.mp3')
    os.close(fd)
    cmd = ['ffmpeg','-y','-i',src_path,'-vn','-ac','1','-ar','16000','-b:a','64k',out]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        # maybe no audio track; create empty
        raise RuntimeError('Could not extract audio from this video. Make sure the video has an audio track.')
    return out


def _chunk_audio_if_needed(audio_path: str, max_bytes: int):
    size = os.path.getsize(audio_path)
    dur = _probe_duration(audio_path) or 0.0
    if size <= max_bytes:
        return [(audio_path, 0.0, dur)]
    # split by duration proportionally with margin
    # 64kbps mono ~ 8KB/s, 24MB ~ 3000s; but be safe
    chunk_seconds = max(60, int(dur * (max_bytes / size) * 0.85)) if dur > 0 else 600
    chunks = []
    start = 0.0
    idx = 0
    while start < dur - 0.5:
        end = min(dur, start + chunk_seconds)
        fd, out = tempfile.mkstemp(prefix=f'tx_chunk{idx}_', suffix='.mp3')
        os.close(fd)
        cmd = ['ffmpeg','-y','-ss',str(start),'-to',str(end),'-i',audio_path,'-ac','1','-ar','16000','-b:a','64k',out]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError('Failed to chunk audio for transcription.')
        # if chunk still too big, recurse by halving
        if os.path.getsize(out) > max_bytes and (end-start) > 30:
            os.remove(out)
            # halve chunk_seconds
            chunk_seconds = max(30, chunk_seconds // 2)
            continue
        chunks.append((out, start, end-start))
        start = end
        idx += 1
    return chunks or [(audio_path, 0.0, dur)]


def _transcribe_one_chunk(chunk_path: str, *, provider: str, api_key: str, key_record: AIProviderKey, model: str, language: str) -> dict:
    # Default to OpenAI transcription. Also support custom OpenAI-compatible endpoints.
    if provider in (AIProviderKey.PROVIDER_OPENAI, AIProviderKey.PROVIDER_CUSTOM, ''):
        base = guarded_base_url(key_record.base_url, 'https://api.openai.com/v1')
        url = f'{base}/audio/transcriptions'
        use_model = model or 'gpt-4o-mini-transcribe'
        # gpt-4o-transcribe / gpt-4o-mini-transcribe support json or text; verbose_json not always supported the same as whisper.
        # We'll request json and also try to get word-level timestamps via prompt+format when possible.
        headers = {'Authorization': f'Bearer {api_key}'}
        data = {
            'model': use_model,
            'response_format': 'json',
        }
        # Ask to include fillers/um/uh in transcript (spec notes whisper may omit them)
        prompt = 'Transcribe verbatim including filler words like um, uh, hmm. Preserve punctuation.'
        data['prompt'] = prompt
        if language:
            data['language'] = language
        with open(chunk_path, 'rb') as f:
            files = {'file': (os.path.basename(chunk_path), f, 'audio/mpeg')}
            r = requests.post(url, headers=headers, data=data, files=files, timeout=300)
        if r.status_code >= 400:
            # fallback: try whisper-1 only if explicitly chosen? No - whisper-1 is deprecated; don't target.
            # try without prompt/model tweaks
            raise RuntimeError(f'Transcription failed (HTTP {r.status_code}): {_safe_err(r)}')
        payload = r.json()
        text = payload.get('text') or ''
        words = []
        # Some responses may include words/segments
        for w in (payload.get('words') or []):
            words.append({'start': float(w.get('start',0)), 'end': float(w.get('end',0)), 'word': w.get('word') or w.get('text','')})
        if not words:
            for seg in (payload.get('segments') or []):
                seg_text = seg.get('text') or ''
                seg_start = float(seg.get('start', 0))
                seg_end = float(seg.get('end', seg_start))
                if seg.get('words'):
                    for w in seg.get('words'):
                        words.append({'start': float(w.get('start',0)), 'end': float(w.get('end',0)), 'word': w.get('word') or w.get('text','')})
                else:
                    words.extend(_approx_words_from_text(seg_text, seg_start, seg_end))
        if not words and text:
            dur = _probe_duration(chunk_path) or 0.0
            words = _approx_words_from_text(text, 0.0, dur)
        return {'text': text, 'words': words, 'language': payload.get('language') or language}

    if provider == AIProviderKey.PROVIDER_GEMINI:
        # Gemini generateContent with inline audio (for smaller chunks)
        base = guarded_base_url(key_record.base_url, 'https://generativelanguage.googleapis.com/v1beta')
        use_model = model or 'gemini-flash-latest'
        url = f'{base}/models/{use_model}:generateContent'
        import base64
        with open(chunk_path, 'rb') as f:
            b64 = base64.b64encode(f.read()).decode('ascii')
        body = {
            'contents': [{
                'parts': [
                    {'text': 'Transcribe this audio verbatim. Return JSON with keys text (string) and words (array of {start,end,word} in seconds). Include filler words um/uh. ' + (f'Language hint: {language}.' if language else '')},
                    {'inline_data': {'mime_type': 'audio/mpeg', 'data': b64}}
                ]
            }],
            'generationConfig': {'temperature': 0.1, 'responseMimeType': 'application/json'}
        }
        r = requests.post(url, params={'key': api_key}, json=body, timeout=300)
        if r.status_code >= 400:
            raise RuntimeError(f'Gemini transcription failed (HTTP {r.status_code}): {_safe_err(r)}')
        payload = r.json()
        text_out = _gemini_text(payload)
        return _parse_transcript_json(text_out, chunk_path)

    if provider == AIProviderKey.PROVIDER_OPENROUTER:
        # OpenRouter - use chat completions with audio not universally supported; fall back to instructing user.
        # But we can try OpenAI-compatible audio endpoint via OpenRouter if model supports; else error clearly.
        base = guarded_base_url(key_record.base_url, 'https://openrouter.ai/api/v1')
        url = f'{base}/audio/transcriptions'
        use_model = model or 'openai/gpt-4o-mini-transcribe'
        headers = {'Authorization': f'Bearer {api_key}'}
        data = {'model': use_model, 'response_format': 'json', 'prompt': 'Transcribe verbatim including filler words like um, uh, hmm.'}
        if language: data['language'] = language
        with open(chunk_path, 'rb') as f:
            files = {'file': (os.path.basename(chunk_path), f, 'audio/mpeg')}
            r = requests.post(url, headers=headers, data=data, files=files, timeout=300)
        if r.status_code >= 400:
            raise RuntimeError(f'Transcription via OpenRouter failed (HTTP {r.status_code}). For transcription, use an OpenAI key (gpt-4o-mini-transcribe) or a provider that supports audio transcription.')
        payload = r.json()
        text = payload.get('text') or ''
        words = []
        for w in (payload.get('words') or []):
            words.append({'start': float(w.get('start',0)), 'end': float(w.get('end',0)), 'word': w.get('word') or w.get('text','')})
        if not words and text:
            words = _approx_words_from_text(text, 0.0, _probe_duration(chunk_path) or 0.0)
        return {'text': text, 'words': words, 'language': payload.get('language') or language}

    raise RuntimeError(f'Unsupported transcription provider: {provider}')


def _parse_transcript_json(text_out: str, chunk_path: str) -> dict:
    obj = None
    # Models reply in different shapes: {"text":..., "words":[...]} or a bare
    # words array [...]. Try the widest JSON span first, then a bare array.
    for pattern in (r'\{.*\}', r'\[.*\]'):
        m = re.search(pattern, text_out, re.S)
        if not m:
            continue
        try:
            obj = json.loads(m.group(0))
            break
        except Exception:
            continue
    if obj is None:
        try:
            obj = json.loads(text_out)
        except Exception:
            obj = {'text': text_out, 'words': []}
    if isinstance(obj, list):
        raw_words = obj
        text = ''
        language = ''
    elif isinstance(obj, dict):
        raw_words = obj.get('words') or obj.get('segments') or []
        text = str(obj.get('text') or obj.get('transcript') or '')
        language = obj.get('language') or ''
    else:
        raw_words = []
        text = str(obj or text_out)
        language = ''
    words = []
    for w in raw_words:
        if not isinstance(w, dict):
            continue
        try:
            words.append({'start': float(w.get('start', 0)), 'end': float(w.get('end', w.get('start', 0))), 'word': str(w.get('word') or w.get('text') or '')})
        except Exception:
            pass
    if not text and words:
        text = ' '.join(w['word'] for w in words).strip()
    if not words and text:
        words = _approx_words_from_text(text, 0.0, _probe_duration(chunk_path) or 0.0)
    return {'text': text, 'words': words, 'language': language}


def _approx_words_from_text(text: str, start: float, end: float):
    toks = [t for t in re.split(r'\s+', text.strip()) if t]
    if not toks:
        return []
    dur = max(0.1, end - start)
    step = dur / len(toks)
    words = []
    for i, t in enumerate(toks):
        ws = start + i * step
        we = min(end, ws + step)
        words.append({'start': ws, 'end': we, 'word': t})
    return words


def _gemini_text(payload: dict) -> str:
    try:
        parts = payload['candidates'][0]['content']['parts']
        return ''.join(p.get('text','') for p in parts if isinstance(p, dict))
    except Exception:
        return ''


def _safe_err(r: requests.Response) -> str:
    try:
        j = r.json()
        # avoid leaking keys; just return message-ish fields
        if isinstance(j, dict):
            err = j.get('error')
            if isinstance(err, dict):
                return str(err.get('message') or err.get('type') or 'error')[:300]
            return str(j)[:300]
    except Exception:
        pass
    return (r.text or '')[:300]


# ----------------------------- Moment scoring -----------------------------

def score_moments(transcript: dict, *, provider: str, key_record: AIProviderKey, options: dict) -> list[dict]:
    """Return 1-5 strong candidate moments. Uses user's own LLM key."""
    words = transcript.get('words') or []
    text = transcript.get('text') or ''
    duration = float(words[-1]['end']) if words else 0.0
    if not text.strip():
        return []

    api_key = key_record.get_key()
    model = (options.get('scoring_model') or key_record.model_name or '').strip()
    provider = (provider or '').lower()

    prompt = _scoring_prompt(text, words, duration)
    raw = _call_llm(provider=provider, api_key=api_key, key_record=key_record, model=model, prompt=prompt)
    candidates = _parse_candidates_json(raw)
    # normalize & enforce rules
    cleaned = []
    for c in candidates:
        try:
            start = float(c.get('start', 0))
            end = float(c.get('end', 0))
        except Exception:
            continue
        if end <= start:
            continue
        dur = end - start
        if dur < 20:
            end = min(duration or end + (30-dur), start + 60)
            dur = end - start
        if dur > 75:
            end = start + 60
            dur = 60
        if dur < 20 or dur > 75:
            continue
        start = max(0.0, start)
        if duration and end > duration:
            end = duration
        cleaned.append({
            'start': round(start, 2),
            'end': round(end, 2),
            'score': float(c.get('score', 0) or 0),
            'title': str(c.get('title') or 'Short clip')[:100],
            'hashtags': [str(h).strip().lstrip('#') for h in (c.get('hashtags') or []) if str(h).strip()][:8],
            'hook': str(c.get('hook') or '')[:200],
            'reason': str(c.get('reason') or '')[:300],
        })
    cleaned.sort(key=lambda x: x['score'], reverse=True)
    # keep top 1-5, non-overlapping-ish
    picked = []
    for c in cleaned:
        if len(picked) >= 5:
            break
        if any(abs(c['start'] - p['start']) < 15 for p in picked):
            continue
        picked.append(c)
    if not picked and cleaned:
        picked = cleaned[:1]
    # fallback if LLM failed to return usable JSON
    if not picked:
        picked = _fallback_candidates(words, duration)
    return picked[:5]


def _scoring_prompt(text: str, words: list[dict], duration: float) -> str:
    # include a compact timed transcript (sampled) to keep tokens reasonable
    lines = []
    # build lines every ~10 seconds
    if words:
        bucket = []
        bucket_start = words[0]['start']
        for w in words:
            bucket.append(w.get('word',''))
            if float(w.get('end',0)) - bucket_start >= 12:
                lines.append(f"[{_fmt_ts(bucket_start)}] {' '.join(bucket)}")
                bucket = []
                bucket_start = float(w.get('end',0))
        if bucket:
            lines.append(f"[{_fmt_ts(bucket_start)}] {' '.join(bucket)}")
    timed = '\n'.join(lines[:400])
    return f"""You are an expert short-form video editor. Analyze this transcript and pick ONLY the strongest moments for vertical Shorts.
Rules:
- Return 1 to 5 candidates MAX. Never more than 5. A long video should produce a small number of strong clips, not many mediocre ones.
- Each candidate must be 30 to 60 seconds long.
- Score on: hook strength (first 3 seconds), emotion/energy, key moment/insight, topic change/clarity, shareability.
- Prefer moments with a clear hook and a satisfying point.
- Do NOT guarantee virality; just pick the strongest moments.
- Return STRICT JSON only: {{"candidates":[{{"start":<seconds number>,"end":<seconds number>,"score":<0-100>,"title":"...","hook":"...","hashtags":["#..."],"reason":"..."}}]}}

Video duration: {duration:.1f} seconds.
Transcript:
{timed if timed else text[:12000]}
"""


def _fmt_ts(s: float) -> str:
    s = max(0, int(s))
    m, sec = divmod(s, 60)
    h, m = divmod(m, 60)
    if h: return f"{h}:{m:02d}:{sec:02d}"
    return f"{m}:{sec:02d}"


def _call_llm(*, provider: str, api_key: str, key_record: AIProviderKey, model: str, prompt: str) -> str:
    provider = (provider or '').lower()
    if provider == AIProviderKey.PROVIDER_GEMINI:
        base = guarded_base_url(key_record.base_url, 'https://generativelanguage.googleapis.com/v1beta')
        use_model = model or 'gemini-flash-latest'
        url = f'{base}/models/{use_model}:generateContent'
        body = {
            'contents': [{'parts': [{'text': prompt}]}],
            'generationConfig': {'temperature': 0.2, 'responseMimeType': 'application/json'}
        }
        r = requests.post(url, params={'key': api_key}, json=body, timeout=120)
        if r.status_code >= 400:
            raise RuntimeError(f'Moment scoring failed (HTTP {r.status_code}): {_safe_err(r)}')
        return _gemini_text(r.json())

    # OpenAI-compatible (OpenRouter, OpenAI, custom)
    if provider == AIProviderKey.PROVIDER_OPENAI:
        base = guarded_base_url(key_record.base_url, 'https://api.openai.com/v1')
        use_model = model or 'gpt-4o-mini'
    elif provider == AIProviderKey.PROVIDER_OPENROUTER:
        base = guarded_base_url(key_record.base_url, 'https://openrouter.ai/api/v1')
        use_model = model or 'meta/muse-ember-1.1:free'
    else:
        base = guarded_base_url(key_record.base_url, '')
        use_model = model or 'gpt-4o-mini'
        if not base:
            raise RuntimeError('Custom provider base URL is required for moment scoring.')

    url = f'{base}/chat/completions'
    headers = {'Authorization': f'Bearer {api_key}', 'Content-Type': 'application/json'}
    body = {
        'model': use_model,
        'messages': [
            {'role': 'system', 'content': 'You return strict JSON only.'},
            {'role': 'user', 'content': prompt},
        ],
        'temperature': 0.2,
        'response_format': {'type': 'json_object'},
    }
    r = requests.post(url, headers=headers, json=body, timeout=120)
    if r.status_code >= 400:
        # retry without response_format (some providers don't support it)
        body.pop('response_format', None)
        r2 = requests.post(url, headers=headers, json=body, timeout=120)
        if r2.status_code >= 400:
            raise RuntimeError(f'Moment scoring failed (HTTP {r.status_code}): {_safe_err(r)}')
        r = r2
    payload = r.json()
    try:
        return payload['choices'][0]['message']['content']
    except Exception:
        return json.dumps(payload)


def _parse_candidates_json(raw: str) -> list[dict]:
    try:
        m = re.search(r'\{.*\}', raw, re.S)
        obj = json.loads(m.group(0) if m else raw)
        cands = obj.get('candidates') or obj.get('moments') or obj.get('clips') or []
        if isinstance(cands, list):
            return cands
    except Exception:
        pass
    # try array
    try:
        m = re.search(r'\[.*\]', raw, re.S)
        arr = json.loads(m.group(0) if m else raw)
        if isinstance(arr, list):
            return arr
    except Exception:
        pass
    return []


def _fallback_candidates(words: list[dict], duration: float) -> list[dict]:
    if duration <= 0 and words:
        duration = float(words[-1].get('end', 0))
    if duration <= 0:
        return []
    # pick up to 3 evenly spaced 45s windows
    out = []
    n = 1 if duration < 120 else min(5, max(1, int(duration // 300) + 1))
    window = min(55.0, max(30.0, duration if duration < 60 else 45.0))
    for i in range(n):
        start = min(max(0.0, (duration * (i + 1) / (n + 1)) - window/2), max(0.0, duration-window))
        end = min(duration, start + window)
        out.append({'start': round(start,2), 'end': round(end,2), 'score': 50 - i, 'title': f'Highlight {i+1}', 'hashtags': ['shorts'], 'hook': '', 'reason': 'fallback'})
    return out


# ----------------------------- Silence / VAD -----------------------------

def detect_silence_intervals(media_path: str, *, transcript: dict, seg_start: float, seg_end: float):
    """Return list of (start,end) silence intervals RELATIVE TO SEGMENT start seconds.

    Uses ffmpeg silencedetect (reliable, free). Word timestamps can also indicate gaps.
    """
    # ffmpeg silencedetect on the segment
    # we analyze the specific segment by extracting it temp? Easier: run on whole file and filter.
    cmd = [
        'ffmpeg','-hide_banner','-i', media_path,
        '-af', 'silencedetect=noise=-35dB:d=0.4',
        '-f','null','-'
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    out = (proc.stderr or '') + (proc.stdout or '')
    intervals = []
    cur_s = None
    for line in out.splitlines():
        m1 = re.search(r'silence_start:\s*([0-9.]+)', line)
        m2 = re.search(r'silence_end:\s*([0-9.]+)', line)
        if m1:
            cur_s = float(m1.group(1))
        if m2 and cur_s is not None:
            e = float(m2.group(1))
            if e - cur_s >= 0.3:
                intervals.append((cur_s, e))
            cur_s = None
    # intervals are relative to media_path (which may already be a segment); keep as-is
    # clamp small leading/trailing
    return [(s,e) for s,e in intervals if (e-s) >= 0.3 and (e-s) <= 30.0]


# ----------------------------- Reframe / captions -----------------------------

def make_vertical_reframe(src_path: str, out_path: str, *, target_w: int = 1080, target_h: int = 1920):
    """Face-tracked 9:16 reframe using OpenCV YuNet. Falls back to blurred background."""
    try:
        _reframe_with_face_track(src_path, out_path, target_w, target_h)
        if os.path.exists(out_path) and os.path.getsize(out_path) > 0:
            return
    except Exception:
        pass
    # fallback: blurred background padding
    _blur_bg_reframe(src_path, out_path, target_w, target_h)


def _blur_bg_reframe(src_path: str, out_path: str, target_w: int, target_h: int):
    vf = (
        f"split=2[bg][fg];"
        f"[bg]scale={target_w}:{target_h}:force_original_aspect_ratio=increase,crop={target_w}:{target_h},boxblur=20:5[bg2];"
        f"[fg]scale={target_w}:{target_h}:force_original_aspect_ratio=decrease[fg2];"
        f"[bg2][fg2]overlay=(W-w)/2:(H-h)/2,format=yuv420p"
    )
    _run_ffmpeg(['ffmpeg','-y','-i',src_path,'-vf',vf,'-c:v','libx264','-preset','veryfast','-crf','23','-c:a','aac','-movflags','+faststart',out_path])


def _reframe_with_face_track(src_path: str, out_path: str, target_w: int, target_h: int):
    import cv2
    import numpy as np

    cap = cv2.VideoCapture(src_path)
    if not cap.isOpened():
        raise RuntimeError('Could not open video for reframing')
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    src_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
    src_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    if src_w <= 0 or src_h <= 0:
        cap.release()
        raise RuntimeError('Invalid video dimensions')

    # sample faces every 0.3s
    sample_every = max(1, int(round(fps * 0.3)))
    detector = _get_yunet_detector()
    samples = []  # (frame_idx, center_x, center_y)
    frame_idx = 0
    last_face = None
    while True:
        ret, frame = cap.read()
        if not ret:
            break
        if frame_idx % sample_every == 0:
            face = _detect_primary_face(detector, frame)
            if face is not None:
                last_face = face
            if last_face is not None:
                samples.append((frame_idx, last_face[0], last_face[1]))
        frame_idx += 1
    cap.release()

    if not samples:
        raise RuntimeError('No face detected')

    # smooth path
    xs = np.array([s[1] for s in samples], dtype=np.float32)
    ys = np.array([s[2] for s in samples], dtype=np.float32)
    # simple moving average smoothing
    def smooth(arr, k=7):
        if len(arr) < 3: return arr
        k = max(3, k | 1)
        pad = k // 2
        padded = np.pad(arr, (pad,pad), mode='edge')
        kernel = np.ones(k) / k
        return np.convolve(padded, kernel, mode='valid')
    xs = smooth(xs, 9)
    ys = smooth(ys, 9)

    # map sample index to frame
    keyframes = {}
    for i, (fi, _, _) in enumerate(samples):
        keyframes[fi] = (float(xs[i]), float(ys[i]))

    # compute crop window per frame and render via ffmpeg using a crop expression? Easier: render with opencv writer.
    # But encoding via opencv is less reliable; instead generate a per-frame crop plan and use ffmpeg crop with sendcmd?
    # Simpler/reliable: write a temporary video using cv2 and then mux original audio.
    cap = cv2.VideoCapture(src_path)
    if not cap.isOpened():
        raise RuntimeError('Could not reopen video')
    fd, tmp_silent = tempfile.mkstemp(prefix='rf_', suffix='.mp4')
    os.close(fd)
    fourcc = cv2.VideoWriter_fourcc(*'mp4v')
    writer = cv2.VideoWriter(tmp_silent, fourcc, fps, (target_w, target_h))
    if not writer.isOpened():
        cap.release()
        raise RuntimeError('Could not open video writer')

    crop_w = int(round(src_h * (target_w / target_h)))  # width of 9:16 crop in source pixels
    crop_h = src_h
    if crop_w > src_w:
        crop_w = src_w
        crop_h = int(round(src_w * (target_h / target_w)))
    # clamp crop dims
    crop_w = max(2, min(src_w, crop_w))
    crop_h = max(2, min(src_h, crop_h))

    # build per-frame centers by interpolation
    sample_frames = np.array([s[0] for s in samples], dtype=np.float32)
    sample_x = np.array([keyframes[s[0]][0] for s in samples], dtype=np.float32)
    sample_y = np.array([keyframes[s[0]][1] for s in samples], dtype=np.float32)

    def interp(frame_i):
        if len(sample_frames) == 1:
            return float(sample_x[0]), float(sample_y[0])
        x = float(np.interp(frame_i, sample_frames, sample_x))
        y = float(np.interp(frame_i, sample_frames, sample_y))
        return x, y

    frame_i = 0
    while True:
        ret, frame = cap.read()
        if not ret:
            break
        cx, cy = interp(frame_i)
        # compute crop top-left
        x1 = int(round(cx - crop_w / 2))
        y1 = int(round(cy - crop_h / 2))
        x1 = max(0, min(src_w - crop_w, x1))
        y1 = max(0, min(src_h - crop_h, y1))
        crop = frame[y1:y1+crop_h, x1:x1+crop_w]
        if crop.size == 0:
            crop = frame
        resized = cv2.resize(crop, (target_w, target_h), interpolation=cv2.INTER_LINEAR)
        writer.write(resized)
        frame_i += 1
    cap.release()
    writer.release()

    # mux audio from original
    cmd = ['ffmpeg','-y','-i',tmp_silent,'-i',src_path,'-map','0:v:0','-map','1:a:0?','-c:v','libx264','-preset','veryfast','-crf','23','-c:a','aac','-shortest','-movflags','+faststart',out_path]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    try: os.remove(tmp_silent)
    except Exception: pass
    if proc.returncode != 0:
        # fallback to silent video if mux fails
        import shutil
        shutil.move(tmp_silent, out_path) if os.path.exists(tmp_silent) else None


def _get_yunet_detector():
    import cv2
    # Prefer bundled/model cache
    model_path = _ensure_yunet_model()
    # FaceDetectorYN_create signature varies by OpenCV version
    try:
        return cv2.FaceDetectorYN_create(model_path, '', (320, 320), 0.6, 0.3, 5000)
    except Exception:
        return cv2.FaceDetectorYN.create(model_path, '', (320, 320), 0.6, 0.3, 5000)


def _ensure_yunet_model() -> str:
    # cache in temp/app dir
    base = Path(tempfile.gettempdir()) / 'ai_video_editor_models'
    base.mkdir(parents=True, exist_ok=True)
    model_path = base / 'face_detection_yunet_2023mar.onnx'
    if model_path.exists() and model_path.stat().st_size > 10000:
        return str(model_path)
    url = 'https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx'
    r = requests.get(url, timeout=60)
    r.raise_for_status()
    model_path.write_bytes(r.content)
    return str(model_path)


def _detect_primary_face(detector, frame):
    import cv2
    h, w = frame.shape[:2]
    try:
        detector.setInputSize((w, h))
    except Exception:
        pass
    try:
        _, faces = detector.detect(frame)
    except Exception:
        return None
    if faces is None or len(faces) == 0:
        return None
    # pick largest face
    best = None
    best_area = -1
    for f in faces:
        x, y, fw, fh = f[:4]
        area = float(fw) * float(fh)
        if area > best_area:
            best_area = area
            best = f
    if best is None:
        return None
    x, y, fw, fh = best[:4]
    cx = float(x + fw / 2)
    cy = float(y + fh / 2)
    return (cx, cy, float(fw), float(fh))


def burn_captions_and_encode(src_path: str, out_path: str, *, srt_path: str | None):
    if srt_path and os.path.exists(srt_path):
        # burn subtitles (basic style; template styling can be expanded)
        # escape path for ffmpeg filter
        srt_escaped = srt_path.replace('\\', '/').replace(':', '\\:')
        vf = f"subtitles='{srt_escaped}':force_style='FontName=Arial,FontSize=18,PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,BorderStyle=1,Outline=2,Shadow=0,MarginV=60,Alignment=2'"
        cmd = ['ffmpeg','-y','-i',src_path,'-vf',vf,'-c:v','libx264','-preset','veryfast','-crf','23','-c:a','aac','-movflags','+faststart',out_path]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode == 0:
            return
    # fallback: just encode
    _run_ffmpeg(['ffmpeg','-y','-i',src_path,'-c:v','libx264','-preset','veryfast','-crf','23','-c:a','aac','-movflags','+faststart',out_path])


def _run_ffmpeg(cmd):
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout or 'ffmpeg failed')[-1500:])
    return proc


def _probe_duration(path: str) -> float:
    try:
        proc = subprocess.run(['ffprobe','-v','error','-show_entries','format=duration','-of','default=noprint_wrappers=1:nokey=1', path], capture_output=True, text=True)
        if proc.returncode == 0:
            v = (proc.stdout or '').strip()
            return float(v) if v else 0.0
    except Exception:
        pass
    return 0.0


def build_caption_lines(words, *, max_chars: int = 28, max_duration: float = 2.2) -> list[dict]:
    """Group word timestamps into short, readable caption lines.

    Returns ``[{'start': float, 'end': float, 'text': str}, ...]`` sorted by
    start time. Words with no usable text/timing are skipped; a word whose
    end precedes its start is given a short minimum duration so downstream
    SRT writers never emit zero-length cues.
    """
    cleaned: list[dict] = []
    for word in words or []:
        if not isinstance(word, dict):
            continue
        text = str(word.get('word') or word.get('text') or '').strip()
        if not text:
            continue
        try:
            start = float(word.get('start', 0) or 0)
            end = float(word.get('end', start) or start)
        except (TypeError, ValueError):
            continue
        if end <= start:
            end = start + 0.3
        cleaned.append({'start': start, 'end': end, 'word': text})
    cleaned.sort(key=lambda w: (w['start'], w['end']))

    lines: list[dict] = []
    current: list[str] = []
    line_start: float | None = None
    last_end = 0.0

    def flush() -> None:
        nonlocal current, line_start, last_end
        text = ' '.join(current).strip()
        if text and line_start is not None:
            lines.append({'start': float(line_start), 'end': float(max(last_end, line_start + 0.3)), 'text': text})
        current = []
        line_start = None

    for word in cleaned:
        if line_start is None:
            line_start = word['start']
        current.append(word['word'])
        last_end = word['end']
        text = ' '.join(current).strip()
        if len(text) >= max_chars or (last_end - line_start) >= max_duration or text.endswith(('.', '!', '?')):
            flush()
    flush()
    return lines


# ----------------------------- Voiceover (TTS) -----------------------------

def synthesize_speech(text: str, *, provider: str, key_record: AIProviderKey, voice: str = '', model: str = '') -> bytes:
    """Synthesize speech with the user's own BYOK key. Returns MP3 bytes.

    Supports ElevenLabs and OpenAI-compatible speech endpoints. The key is
    only ever sent to the provider the user chose; nothing is logged.
    """
    clean_text = str(text or '').strip()
    if not clean_text:
        raise RuntimeError('Voiceover text is required.')
    if len(clean_text) > 5000:
        raise RuntimeError('Voiceover text is too long. Split it into shorter clips.')

    api_key = key_record.get_key()
    if not api_key:
        raise RuntimeError('No API key saved for the selected voiceover provider.')
    provider = (provider or '').strip().lower()
    requested_model = str(model or '').strip()

    if provider == AIProviderKey.PROVIDER_ELEVENLABS:
        voice_id = str(voice or '').strip()
        if not voice_id:
            raise RuntimeError('Enter an ElevenLabs voice ID for voiceover generation.')
        base = guarded_base_url(key_record.base_url, 'https://api.elevenlabs.io/v1')
        use_model = requested_model or str(key_record.model_name or '').strip()
        if not use_model or 'transcribe' in use_model.lower():
            use_model = 'eleven_multilingual_v2'
        from urllib.parse import quote
        url = f'{base}/text-to-speech/{quote(voice_id, safe="")}'
        headers = {'xi-api-key': api_key, 'Accept': 'audio/mpeg', 'Content-Type': 'application/json'}
        body = {
            'text': clean_text,
            'model_id': use_model,
            'output_format': 'mp3_44100_128',
            'voice_settings': {'stability': 0.5, 'similarity_boost': 0.75},
        }
        r = requests.post(url, headers=headers, json=body, timeout=180)
        if r.status_code >= 400:
            raise RuntimeError(f'Voiceover failed (HTTP {r.status_code}): {_safe_err(r)}')
        if not r.content:
            raise RuntimeError('Voiceover provider returned no audio.')
        return r.content

    if provider in (AIProviderKey.PROVIDER_OPENAI, AIProviderKey.PROVIDER_CUSTOM):
        base = guarded_base_url(key_record.base_url, 'https://api.openai.com/v1')
        if provider == AIProviderKey.PROVIDER_CUSTOM and not base:
            raise RuntimeError('Custom provider base URL is required for voiceover generation.')
        use_model = requested_model or str(key_record.model_name or '').strip()
        if not use_model or 'transcribe' in use_model.lower():
            use_model = 'gpt-4o-mini-tts'
        url = f'{base}/audio/speech'
        headers = {'Authorization': f'Bearer {api_key}', 'Content-Type': 'application/json'}
        body = {
            'model': use_model,
            'input': clean_text,
            'voice': str(voice or '').strip() or 'alloy',
            'response_format': 'mp3',
        }
        r = requests.post(url, headers=headers, json=body, timeout=180)
        if r.status_code >= 400:
            raise RuntimeError(f'Voiceover failed (HTTP {r.status_code}): {_safe_err(r)}')
        if not r.content:
            raise RuntimeError('Voiceover provider returned no audio.')
        return r.content

    raise RuntimeError('Voiceover supports ElevenLabs or an OpenAI-compatible speech provider. Add that key in Settings first.')
