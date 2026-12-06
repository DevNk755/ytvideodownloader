import json
import os
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from django.conf import settings
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET, require_POST

from .engine import (
    ExtractionError,
    analyze_url,
    detect_playlist_url,
    download_media,
    download_playlist,
    get_ffmpeg_executable,
    get_js_runtimes,
)
from .models import DownloadJob

_JOBS_LOCK = threading.Lock()
_ACTIVE_JOBS: dict[str, dict[str, Any]] = {}


def _cleanup_expired_jobs(max_age_seconds: int = 1800) -> None:
    """Remove temporary files for finished ephemeral jobs older than max_age_seconds."""
    now = time.time()
    expired_ids: list[str] = []
    with _JOBS_LOCK:
        for jid, data in _ACTIVE_JOBS.items():
            if data.get('status') in ('completed', 'failed') and (now - data.get('_ts', now)) > max_age_seconds:
                expired_ids.append(jid)
        for jid in expired_ids:
            _ACTIVE_JOBS.pop(jid, None)

    for jid in expired_ids:
        job_dir = Path(settings.DOWNLOADS_ROOT) / jid
        if job_dir.exists():
            shutil.rmtree(job_dir, ignore_errors=True)


def _format_size(size_val: int) -> str:
    size = float(size_val or 0)
    if size <= 0:
        return ''
    for unit in ('B', 'KB', 'MB', 'GB'):
        if size < 1024.0:
            return f'{size:.1f} {unit}' if unit != 'B' else f'{int(size)} B'
        size /= 1024.0
    return f'{size:.2f} TB'


def _serialize_job(job: dict[str, Any]) -> dict[str, Any]:
    file_path = job.get('file_path', '')
    file_ready = bool(job.get('status') == 'completed' and file_path and os.path.exists(file_path))
    file_size = int(job.get('file_size') or 0)
    downloaded_bytes = int(job.get('downloaded_bytes') or 0)
    total_bytes = int(job.get('total_bytes') or 0)
    return {
        'id': job['id'],
        'url': job.get('url', ''),
        'title': job.get('title', 'Preparing download...'),
        'thumbnail': job.get('thumbnail', ''),
        'platform': job.get('platform', 'Web'),
        'format_choice': job.get('format_choice', 'best_mp4'),
        'quality_label': job.get('quality_label', 'Best Quality (MP4)'),
        'algorithm_used': job.get('algorithm_used', ''),
        'status': job.get('status', 'extracting'),
        'progress': round(float(job.get('progress') or 0.0), 1),
        'speed': job.get('speed', ''),
        'eta': job.get('eta', ''),
        'downloaded_bytes': downloaded_bytes,
        'total_bytes': total_bytes,
        'human_downloaded': _format_size(downloaded_bytes),
        'human_total': _format_size(total_bytes),
        'stage_message': job.get('stage_message', ''),
        'file_name': job.get('file_name', ''),
        'file_size': file_size,
        'human_file_size': _format_size(file_size),
        'error_message': job.get('error_message', ''),
        'file_ready': file_ready,
        'download_url': f'/api/file/{job["id"]}/' if file_ready else '',
    }


@require_GET
def index(request):
    cookie_file = request.session.get('cookie_file', '')
    has_cookie_file = bool(cookie_file and os.path.exists(cookie_file))
    context = {
        'ffmpeg_ready': bool(get_ffmpeg_executable()),
        'ejs_ready': bool(get_js_runtimes()),
        'has_cookie_file': has_cookie_file,
    }
    return render(request, 'downloader/index.html', context)


@require_POST
def api_analyze(request):
    try:
        payload = json.loads(request.body.decode('utf-8'))
    except Exception:
        return JsonResponse({'error': 'Invalid JSON request body.'}, status=400)

    url = (payload.get('url') or '').strip()
    if not url:
        return JsonResponse({'error': 'Please paste a valid video URL.'}, status=400)

    browser_cookies = (payload.get('browser_cookies') or 'none').strip()
    playlist_mode = (payload.get('playlist_mode') or 'auto').strip()
    cookie_file = request.session.get('cookie_file')
    if cookie_file and not os.path.exists(cookie_file):
        cookie_file = None

    try:
        data = analyze_url(
            url,
            browser_cookies=browser_cookies,
            cookie_file=cookie_file,
            playlist_mode=playlist_mode,
        )
        return JsonResponse({'ok': True, 'data': data})
    except ExtractionError as exc:
        return JsonResponse({'ok': False, 'error': str(exc)}, status=422)
    except Exception as exc:
        return JsonResponse({'ok': False, 'error': f'Unexpected error: {exc}'}, status=500)


def _run_download_worker(
    job_id: str,
    url: str,
    format_choice: str,
    browser_cookies: str,
    cookie_file: str | None,
    is_playlist: bool = False,
    selected_entries: list[dict[str, str]] | None = None,
    playlist_title: str = '',
) -> None:
    """Background worker that executes single video or full playlist download."""
    try:
        def on_progress(updates: dict[str, Any]) -> None:
            with _JOBS_LOCK:
                if job_id in _ACTIVE_JOBS:
                    _ACTIVE_JOBS[job_id].update(updates)
                    _ACTIVE_JOBS[job_id]['_ts'] = time.time()

        if is_playlist:
            result = download_playlist(
                job_id=job_id,
                url=url,
                format_choice=format_choice,
                selected_entries=selected_entries,
                playlist_title=playlist_title,
                browser_cookies=browser_cookies,
                cookie_file=cookie_file,
                progress_cb=on_progress,
            )
        else:
            result = download_media(
                job_id=job_id,
                url=url,
                format_choice=format_choice,
                browser_cookies=browser_cookies,
                cookie_file=cookie_file,
                progress_cb=on_progress,
            )

        with _JOBS_LOCK:
            if job_id in _ACTIVE_JOBS:
                _ACTIVE_JOBS[job_id].update({
                    'title': result['title'][:500],
                    'thumbnail': result['thumbnail'][:2000],
                    'platform': result['platform'][:100],
                    'algorithm_used': result['algorithm_used'][:160],
                    'status': 'completed',
                    'progress': 100.0,
                    'speed': '',
                    'eta': 'Done',
                    'stage_message': 'Completed! Ready to save.',
                    'file_path': result['file_path'],
                    'file_name': result['file_name'][:500],
                    'file_size': result['file_size'],
                    'error_message': '',
                    '_ts': time.time(),
                })
    except Exception as exc:
        with _JOBS_LOCK:
            if job_id in _ACTIVE_JOBS:
                _ACTIVE_JOBS[job_id].update({
                    'status': 'failed',
                    'stage_message': 'Download failed',
                    'error_message': str(exc)[:1500],
                    '_ts': time.time(),
                })


@require_POST
def api_download(request):
    try:
        payload = json.loads(request.body.decode('utf-8'))
    except Exception:
        return JsonResponse({'error': 'Invalid JSON request body.'}, status=400)

    url = (payload.get('url') or '').strip()
    if not url:
        return JsonResponse({'error': 'Video URL is required.'}, status=400)

    _cleanup_expired_jobs()

    format_choice = (payload.get('format_choice') or 'best_mp4').strip()
    quality_label = (payload.get('quality_label') or 'Best Quality (MP4)').strip()
    title = (payload.get('title') or 'Fetching video title...').strip()[:500]
    thumbnail = (payload.get('thumbnail') or '').strip()[:2000]
    platform = (payload.get('platform') or 'Web').strip()[:100]
    browser_cookies = (payload.get('browser_cookies') or 'none').strip()
    is_explicit_pl, _ = detect_playlist_url(url)
    is_playlist = bool(payload.get('is_playlist')) or is_explicit_pl
    selected_entries = payload.get('selected_entries') if isinstance(payload.get('selected_entries'), list) else None

    cookie_file = request.session.get('cookie_file')
    if cookie_file and not os.path.exists(cookie_file):
        cookie_file = None

    job_id = str(uuid.uuid4())
    job_data: dict[str, Any] = {
        'id': job_id,
        'url': url,
        'title': title,
        'thumbnail': thumbnail,
        'platform': platform,
        'format_choice': format_choice,
        'quality_label': quality_label,
        'algorithm_used': '',
        'status': 'extracting',
        'progress': 0.0,
        'speed': '',
        'eta': '',
        'stage_message': 'Starting playlist pipeline...' if is_playlist else 'Starting extraction pipeline...',
        'file_path': '',
        'file_name': '',
        'file_size': 0,
        'error_message': '',
        '_ts': time.time(),
    }

    with _JOBS_LOCK:
        _ACTIVE_JOBS[job_id] = job_data

    worker = threading.Thread(
        target=_run_download_worker,
        args=(job_id, url, format_choice, browser_cookies, cookie_file, is_playlist, selected_entries, title),
        daemon=True,
    )
    worker.start()

    return JsonResponse({'ok': True, 'job': _serialize_job(job_data)})


@require_GET
def api_status(request, job_id):
    jid = str(job_id)
    with _JOBS_LOCK:
        job = _ACTIVE_JOBS.get(jid)
        if not job:
            raise Http404('Download session not found.')
        serialized = _serialize_job(dict(job))
    return JsonResponse({'ok': True, 'job': serialized})


@require_GET
def api_file(request, job_id):
    jid = str(job_id)
    with _JOBS_LOCK:
        job = _ACTIVE_JOBS.get(jid)
        file_path = job.get('file_path', '') if job else ''
        file_name = job.get('file_name', '') if job else ''
        status = job.get('status', '') if job else ''

    if status != 'completed' or not file_path or not os.path.exists(file_path):
        raise Http404('Downloaded file is no longer available on server.')
    file_handle = open(file_path, 'rb')
    return FileResponse(file_handle, as_attachment=True, filename=file_name or os.path.basename(file_path))


@require_POST
def api_delete(request, job_id):
    jid = str(job_id)
    with _JOBS_LOCK:
        _ACTIVE_JOBS.pop(jid, None)
    job_dir = Path(settings.DOWNLOADS_ROOT) / jid
    if job_dir.exists():
        shutil.rmtree(job_dir, ignore_errors=True)
    DownloadJob.objects.filter(id=job_id).delete()
    return JsonResponse({'ok': True})


@require_POST
def api_upload_cookies(request):
    uploaded = request.FILES.get('cookies_file')
    if not uploaded:
        return JsonResponse({'ok': False, 'error': 'Please choose a cookies.txt file.'}, status=400)
    if uploaded.size > 2 * 1024 * 1024:
        return JsonResponse({'ok': False, 'error': 'Cookie file is too large (max 2 MB).'}, status=400)

    if not request.session.session_key:
        request.session.create()
    cookies_dir = Path(settings.COOKIES_ROOT)
    cookies_dir.mkdir(parents=True, exist_ok=True)
    target = cookies_dir / f'{request.session.session_key}.txt'
    with open(target, 'wb') as fh:
        for chunk in uploaded.chunks():
            fh.write(chunk)
    request.session['cookie_file'] = str(target)
    return JsonResponse({'ok': True, 'message': 'Cookies uploaded for authenticated sites.'})


@require_POST
def api_clear_cookies(request):
    cookie_file = request.session.pop('cookie_file', None)
    if cookie_file and os.path.exists(cookie_file):
        try:
            os.remove(cookie_file)
        except OSError:
            pass
    return JsonResponse({'ok': True})
