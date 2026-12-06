"""
Multi-Algorithm Video Extraction & Download Engine.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import time
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urljoin, urlparse

import imageio_ffmpeg
import requests
import yt_dlp
from bs4 import BeautifulSoup
from django.conf import settings

DEFAULT_USER_AGENT = (
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
    'AppleWebKit/537.36 (KHTML, like Gecko) '
    'Chrome/132.0.0.0 Safari/537.36'
)

YOUTUBE_DOMAINS = (
    'youtube.com',
    'www.youtube.com',
    'm.youtube.com',
    'music.youtube.com',
    'youtu.be',
    'youtube-nocookie.com',
)

YOUTUBE_CLIENT_STRATEGIES: list[tuple[str, dict[str, Any]]] = [
    ('YouTube EJS + Default Client', {}),
    ('YouTube iOS + Web Client', {'youtube': {'player_client': ['ios', 'web']}}),
    ('YouTube Android + Mobile Web Client', {'youtube': {'player_client': ['android', 'mweb']}}),
    ('YouTube TV Embedded + Safari Client', {'youtube': {'player_client': ['tv', 'web_safari']}}),
]

DIRECT_MEDIA_EXTS = ('.mp4', '.webm', '.mov', '.m4v', '.mkv', '.mp3', '.m4a', '.aac')
STREAM_URL_REGEX = re.compile(
    r'https?://[^\s"\'<>\\()]+?\.(?:mp4|m3u8|mpd|webm|mov|m4v)(?:\?[^\s"\'<>\\()]*)?',
    re.IGNORECASE,
)


class ExtractionError(Exception):
    """Raised when all extraction or download algorithms fail."""


def get_ffmpeg_executable() -> str | None:
    """Resolve FFmpeg binary from system PATH or bundled imageio-ffmpeg."""
    system_ffmpeg = shutil.which('ffmpeg')
    if system_ffmpeg:
        return system_ffmpeg
    try:
        bundled = imageio_ffmpeg.get_ffmpeg_exe()
        if bundled and os.path.exists(bundled):
            return bundled
    except Exception:
        pass
    return None


def get_js_runtimes() -> dict[str, dict[str, str]]:
    """Locate Node.js (or Deno) runtime for yt-dlp YouTube EJS challenge solving."""
    node_path = shutil.which('node') or r'C:\Program Files\nodejs\node.exe'
    if node_path and os.path.exists(node_path):
        return {'node': {'path': node_path}}
    deno_path = shutil.which('deno')
    if deno_path and os.path.exists(deno_path):
        return {'deno': {'path': deno_path}}
    return {}


def is_youtube_url(url: str) -> bool:
    """Return True if the URL points to a YouTube property."""
    host = (urlparse(url).hostname or '').lower()
    return any(host == d or host.endswith(f'.{d}') for d in YOUTUBE_DOMAINS)


def detect_platform(url: str, info: dict[str, Any] | None = None) -> str:
    """Return a clean human-readable platform name."""
    if info and info.get('extractor_key'):
        key = str(info['extractor_key'])
        if key.lower() != 'generic':
            return key
    host = (urlparse(url).hostname or 'Web').lower().lstrip('www.')
    if 'youtu' in host:
        return 'YouTube'
    if 'instagram' in host:
        return 'Instagram'
    if 'tiktok' in host:
        return 'TikTok'
    if 'facebook' in host or 'fb.watch' in host:
        return 'Facebook'
    if 'twitter' in host or 'x.com' in host:
        return 'X (Twitter)'
    if 'reddit' in host:
        return 'Reddit'
    if 'vimeo' in host:
        return 'Vimeo'
    if 'dailymotion' in host:
        return 'Dailymotion'
    return host.split('.')[0].capitalize() if host else 'Web'


def format_duration(seconds: float | int | None) -> str:
    """Convert seconds into HH:MM:SS or MM:SS."""
    if not seconds:
        return 'Live / Unknown'
    total = int(seconds)
    hrs, rem = divmod(total, 3600)
    mins, secs = divmod(rem, 60)
    if hrs > 0:
        return f'{hrs:d}:{mins:02d}:{secs:02d}'
    return f'{mins:d}:{secs:02d}'


def format_bytes(num_bytes: float | int | None) -> str:
    """Human-readable byte formatter."""
    if not num_bytes or num_bytes <= 0:
        return ''
    size = float(num_bytes)
    for unit in ('B', 'KB', 'MB', 'GB'):
        if size < 1024.0:
            return f'{size:.1f} {unit}' if unit != 'B' else f'{int(size)} B'
        size /= 1024.0
    return f'{size:.2f} TB'


def _build_base_ydl_opts(
    browser_cookies: str = 'none',
    cookie_file: str | None = None,
    extra_headers: dict[str, str] | None = None,
    extractor_args: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Construct resilient baseline yt-dlp options."""
    headers = {'User-Agent': DEFAULT_USER_AGENT}
    if extra_headers:
        headers.update(extra_headers)

    opts: dict[str, Any] = {
        'quiet': True,
        'no_warnings': True,
        'noplaylist': True,
        'geo_bypass': True,
        'nocheckcertificate': True,
        'retries': 5,
        'fragment_retries': 5,
        'extractor_retries': 3,
        'socket_timeout': 25,
        'http_headers': headers,
        'windowsfilenames': True,
        'trim_file_name': 180,
    }

    ffmpeg_path = get_ffmpeg_executable()
    if ffmpeg_path:
        opts['ffmpeg_location'] = ffmpeg_path

    js_runtimes = get_js_runtimes()
    if js_runtimes:
        opts['js_runtimes'] = js_runtimes
        opts['remote_components'] = ['ejs:github']

    if extractor_args:
        opts['extractor_args'] = extractor_args

    if cookie_file and os.path.exists(cookie_file):
        opts['cookiefile'] = cookie_file
    elif browser_cookies and browser_cookies.lower() in {'chrome', 'edge', 'firefox', 'brave', 'opera'}:
        opts['cookiesfrombrowser'] = (browser_cookies.lower(),)

    return opts


def _extract_with_ytdlp(
    url: str,
    browser_cookies: str = 'none',
    cookie_file: str | None = None,
    extra_headers: dict[str, str] | None = None,
) -> tuple[dict[str, Any], str, dict[str, Any]]:
    """Attempt extraction using yt-dlp with YouTube multi-client cascade."""
    strategies: list[tuple[str, dict[str, Any]]] = (
        YOUTUBE_CLIENT_STRATEGIES if is_youtube_url(url) else [('Universal yt-dlp Extractor', {})]
    )

    last_error: Exception | None = None
    for label, ext_args in strategies:
        opts = _build_base_ydl_opts(
            browser_cookies=browser_cookies,
            cookie_file=cookie_file,
            extra_headers=extra_headers,
            extractor_args=ext_args or None,
        )
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=False)
                if not info:
                    continue
                if 'entries' in info and info['entries']:
                    entries = [e for e in info['entries'] if e]
                    if entries:
                        info = entries[0]
                if info.get('url') or info.get('formats'):
                    return info, label, ext_args
        except Exception as exc:
            last_error = exc
            continue

    raise ExtractionError(str(last_error) if last_error else 'yt-dlp could not extract media.')


def _score_candidate_url(media_url: str) -> int:
    """Rank discovered stream URLs so playable MP4/HLS streams come first."""
    lower = media_url.lower()
    if any(bad in lower for bad in ('doubleclick', 'googlesyndication', 'analytics', 'pixel', 'sprite', '.jpg', '.png', '.webp')):
        return -100
    score = 0
    if '.mp4' in lower:
        score += 50
    elif '.m3u8' in lower:
        score += 45
    elif '.mpd' in lower:
        score += 40
    elif '.webm' in lower or '.mov' in lower:
        score += 35
    if '1080' in lower or 'hd' in lower:
        score += 10
    if 'preview' in lower or 'thumb' in lower:
        score -= 10
    return score


def sniff_webpage_streams(page_url: str, depth: int = 0) -> dict[str, Any]:
    """HTML5 / OpenGraph / JSON-LD / Iframe / Script stream sniffer."""
    if depth > 1:
        raise ExtractionError('Max iframe recursion depth reached.')

    headers = {
        'User-Agent': DEFAULT_USER_AGENT,
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
        'Accept-Language': 'en-US,en;q=0.9',
        'Referer': page_url,
    }
    resp = requests.get(page_url, headers=headers, timeout=20, allow_redirects=True)
    resp.raise_for_status()

    content_type = (resp.headers.get('Content-Type') or '').lower()
    if content_type.startswith('video/') or content_type.startswith('audio/') or any(
        page_url.lower().split('?')[0].endswith(ext) for ext in DIRECT_MEDIA_EXTS
    ):
        return {
            'title': os.path.basename(urlparse(page_url).path) or 'Direct Media Video',
            'thumbnail': '',
            'candidates': [page_url],
            'referer': page_url,
            'iframes': [],
        }

    html = resp.text
    soup = BeautifulSoup(html, 'html.parser')

    title = ''
    og_title = soup.find('meta', property='og:title')
    if og_title and og_title.get('content'):
        title = og_title['content'].strip()
    elif soup.title and soup.title.string:
        title = soup.title.string.strip()
    if not title:
        title = detect_platform(page_url) + ' Video'

    thumbnail = ''
    og_img = soup.find('meta', property='og:image')
    if og_img and og_img.get('content'):
        thumbnail = urljoin(page_url, og_img['content'].strip())

    raw_candidates: list[str] = []

    for attr_name in ('og:video', 'og:video:url', 'og:video:secure_url', 'twitter:player:stream'):
        for tag in soup.find_all('meta', attrs={'property': attr_name}) + soup.find_all('meta', attrs={'name': attr_name}):
            val = (tag.get('content') or '').strip()
            if val:
                raw_candidates.append(urljoin(page_url, val))

    for tag in soup.find_all(['video', 'source']):
        for attr in ('src', 'data-src', 'data-video-src', 'data-hd-src'):
            val = (tag.get(attr) or '').strip()
            if val and not val.startswith('blob:'):
                raw_candidates.append(urljoin(page_url, val))

    for script in soup.find_all('script', type='application/ld+json'):
        try:
            data = json.loads(script.string or '{}')
            items = data if isinstance(data, list) else [data]
            for item in items:
                if isinstance(item, dict):
                    for key in ('contentUrl', 'embedUrl'):
                        if item.get(key):
                            raw_candidates.append(urljoin(page_url, str(item[key])))
                    if not thumbnail and item.get('thumbnailUrl'):
                        thumb = item['thumbnailUrl']
                        thumbnail = thumb[0] if isinstance(thumb, list) and thumb else str(thumb)
        except Exception:
            pass

    unescaped = html.replace(r'\/', '/').replace(r'\u0026', '&').replace('&amp;', '&')
    for match in STREAM_URL_REGEX.findall(unescaped):
        raw_candidates.append(match)

    iframes: list[str] = []
    for iframe in soup.find_all('iframe'):
        src = (iframe.get('src') or iframe.get('data-src') or '').strip()
        if src and not src.startswith('about:'):
            iframes.append(urljoin(page_url, src))

    seen: set[str] = set()
    scored: list[tuple[int, str]] = []
    for candidate in raw_candidates:
        if candidate not in seen and candidate.startswith(('http://', 'https://')):
            seen.add(candidate)
            score = _score_candidate_url(candidate)
            if score > 0:
                scored.append((score, candidate))

    scored.sort(key=lambda item: item[0], reverse=True)
    candidates = [url for _, url in scored]

    if not candidates and iframes and depth == 0:
        for iframe_url in iframes[:3]:
            try:
                nested = sniff_webpage_streams(iframe_url, depth=1)
                if nested.get('candidates'):
                    return {
                        'title': title or nested['title'],
                        'thumbnail': thumbnail or nested.get('thumbnail', ''),
                        'candidates': nested['candidates'],
                        'referer': iframe_url,
                        'iframes': iframes,
                    }
            except Exception:
                continue

    return {
        'title': title,
        'thumbnail': thumbnail,
        'candidates': candidates,
        'referer': page_url,
        'iframes': iframes,
    }


def build_quality_options(info: dict[str, Any]) -> dict[str, Any]:
    """Categorize extracted streams into clean presets + raw formats."""
    formats = info.get('formats') or []
    has_ffmpeg = bool(get_ffmpeg_executable())

    audio_sizes = [
        f.get('filesize') or f.get('filesize_approx') or 0
        for f in formats
        if f.get('acodec') not in (None, 'none') and f.get('vcodec') in (None, 'none')
    ]
    best_audio_size = max(audio_sizes) if audio_sizes else 0

    heights_best: dict[int, dict[str, Any]] = {}
    raw_formats: list[dict[str, Any]] = []

    for f in formats:
        fmt_id = str(f.get('format_id') or '')
        if not fmt_id:
            continue
        vcodec = f.get('vcodec') or 'none'
        acodec = f.get('acodec') or 'none'
        ext = f.get('ext') or 'mp4'
        height = f.get('height') or 0
        fps = f.get('fps') or ''
        tbr = f.get('tbr') or 0
        fsize = f.get('filesize') or f.get('filesize_approx') or 0
        has_video = vcodec != 'none'
        has_audio = acodec != 'none'

        if has_video and height:
            if has_audio or has_ffmpeg:
                est_size = fsize + (0 if has_audio else best_audio_size)
                existing = heights_best.get(height)
                if not existing or (ext == 'mp4' and existing['ext'] != 'mp4') or tbr > existing['tbr']:
                    heights_best[height] = {
                        'height': height,
                        'ext': ext,
                        'fps': fps,
                        'tbr': tbr,
                        'est_size': est_size,
                        'has_audio': has_audio,
                    }

        if len(raw_formats) < 30:
            kind = 'Video + Audio' if (has_video and has_audio) else ('Video Only' if has_video else 'Audio Only')
            res_text = f'{height}p' if height else (f.get('abr') and f'{int(f["abr"])}kbps' or 'Stream')
            raw_formats.append({
                'id': f'raw:{fmt_id}',
                'label': f'{res_text} · {ext.upper()} ({kind})',
                'ext': ext.upper(),
                'kind': kind,
                'size_text': format_bytes(fsize) or 'Auto',
                'is_video_only': has_video and not has_audio,
            })

    video_presets: list[dict[str, Any]] = [
        {
            'id': 'best_mp4',
            'label': 'Best Quality (Auto MP4)',
            'badge': 'Recommended',
            'ext': 'MP4',
            'size_text': format_bytes(info.get('filesize') or info.get('filesize_approx')) or 'Highest Available',
        }
    ]

    for h in sorted(heights_best.keys(), reverse=True):
        meta = heights_best[h]
        tag = ''
        if h >= 2160:
            tag = '4K UHD'
        elif h >= 1440:
            tag = '2K QHD'
        elif h >= 1080:
            tag = 'Full HD'
        elif h >= 720:
            tag = 'HD'
        fps_note = f' {int(meta["fps"])}fps' if meta.get('fps') and int(meta['fps']) >= 50 else ''
        video_presets.append({
            'id': f'height_{h}',
            'label': f'{h}p{fps_note} MP4',
            'badge': tag,
            'ext': 'MP4',
            'size_text': format_bytes(meta['est_size']) or 'Auto Merge',
        })

    audio_presets: list[dict[str, Any]] = [
        {
            'id': 'audio_mp3',
            'label': 'MP3 Audio (192 kbps)',
            'badge': 'Universal Audio',
            'ext': 'MP3',
            'size_text': format_bytes(best_audio_size) or 'Audio Extract',
        },
        {
            'id': 'audio_m4a',
            'label': 'M4A / AAC Best Audio',
            'badge': 'Original Quality',
            'ext': 'M4A',
            'size_text': format_bytes(best_audio_size) or 'Audio Extract',
        },
    ]

    return {
        'video_presets': video_presets,
        'audio_presets': audio_presets,
        'raw_formats': list(reversed(raw_formats)),
    }


def analyze_url(
    url: str,
    browser_cookies: str = 'none',
    cookie_file: str | None = None,
) -> dict[str, Any]:
    """Run the multi-algorithm inspection pipeline on a URL without downloading."""
    clean_url = url.strip()
    if not clean_url.startswith(('http://', 'https://')):
        clean_url = 'https://' + clean_url

    try:
        info, algorithm, _ = _extract_with_ytdlp(
            clean_url,
            browser_cookies=browser_cookies,
            cookie_file=cookie_file,
        )
        categorized = build_quality_options(info)
        return {
            'url': clean_url,
            'resolved_url': info.get('webpage_url') or clean_url,
            'title': info.get('title') or 'Untitled Video',
            'thumbnail': info.get('thumbnail') or '',
            'uploader': info.get('uploader') or info.get('channel') or 'Unknown Creator',
            'duration': format_duration(info.get('duration')),
            'view_count': info.get('view_count') or 0,
            'platform': detect_platform(clean_url, info),
            'algorithm': algorithm,
            'ffmpeg_ready': bool(get_ffmpeg_executable()),
            **categorized,
        }
    except Exception as ytdlp_err:
        try:
            sniffed = sniff_webpage_streams(clean_url)
            candidates = sniffed.get('candidates') or []
            iframes = sniffed.get('iframes') or []

            for probe_url in (candidates[:2] + iframes[:2]):
                try:
                    info, _, _ = _extract_with_ytdlp(
                        probe_url,
                        browser_cookies=browser_cookies,
                        cookie_file=cookie_file,
                        extra_headers={'Referer': sniffed['referer']},
                    )
                    categorized = build_quality_options(info)
                    return {
                        'url': clean_url,
                        'resolved_url': probe_url,
                        'title': info.get('title') or sniffed['title'],
                        'thumbnail': info.get('thumbnail') or sniffed['thumbnail'],
                        'uploader': info.get('uploader') or detect_platform(clean_url),
                        'duration': format_duration(info.get('duration')),
                        'view_count': info.get('view_count') or 0,
                        'platform': detect_platform(clean_url, info),
                        'algorithm': 'HTML5 Stream Sniffer + yt-dlp',
                        'ffmpeg_ready': bool(get_ffmpeg_executable()),
                        **categorized,
                    }
                except Exception:
                    continue

            if candidates:
                return {
                    'url': clean_url,
                    'resolved_url': candidates[0],
                    'title': sniffed['title'],
                    'thumbnail': sniffed['thumbnail'],
                    'uploader': detect_platform(clean_url),
                    'duration': 'Auto',
                    'view_count': 0,
                    'platform': detect_platform(clean_url),
                    'algorithm': 'Direct Stream Sniffer',
                    'ffmpeg_ready': bool(get_ffmpeg_executable()),
                    'video_presets': [
                        {
                            'id': 'best_mp4',
                            'label': 'Direct Discovered Video Stream',
                            'badge': 'Sniffed Stream',
                            'ext': 'MP4',
                            'size_text': 'Auto',
                        }
                    ],
                    'audio_presets': [
                        {
                            'id': 'audio_mp3',
                            'label': 'Convert Stream to MP3',
                            'badge': 'FFmpeg Audio',
                            'ext': 'MP3',
                            'size_text': 'Auto',
                        }
                    ],
                    'raw_formats': [],
                }
        except Exception:
            pass

        raise ExtractionError(f'Unable to extract video from this URL. Details: {ytdlp_err}')


def _format_selector_for_choice(format_choice: str) -> tuple[str, list[dict[str, Any]], str | None]:
    """Map UI format_choice to yt-dlp format string, postprocessors, and merge format."""
    has_ffmpeg = bool(get_ffmpeg_executable())

    if format_choice == 'audio_mp3':
        postprocessors = (
            [{'key': 'FFmpegExtractAudio', 'preferredcodec': 'mp3', 'preferredquality': '192'}]
            if has_ffmpeg
            else []
        )
        return 'bestaudio/best', postprocessors, None

    if format_choice == 'audio_m4a':
        postprocessors = (
            [{'key': 'FFmpegExtractAudio', 'preferredcodec': 'm4a', 'preferredquality': '192'}]
            if has_ffmpeg
            else []
        )
        return 'bestaudio[ext=m4a]/bestaudio/best', postprocessors, None

    if format_choice.startswith('height_'):
        height_str = format_choice.replace('height_', '').strip()
        if height_str.isdigit():
            h = int(height_str)
            if has_ffmpeg:
                fmt = f'bestvideo[height<={h}][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<={h}]+bestaudio/best[height<={h}]/best'
                return fmt, [], 'mp4'
            return f'best[height<={h}][ext=mp4]/best[height<={h}]/best', [], None

    if format_choice.startswith('raw:'):
        raw_id = format_choice.split(':', 1)[1]
        fmt = f'{raw_id}+bestaudio/{raw_id}' if has_ffmpeg else raw_id
        return fmt, [], ('mp4' if has_ffmpeg else None)

    if has_ffmpeg:
        return 'bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best[ext=mp4]/best', [], 'mp4'
    return 'best[ext=mp4]/best', [], None


def _direct_http_download(
    stream_url: str,
    referer: str,
    dest_dir: Path,
    title_hint: str,
    progress_cb: Callable[[dict[str, Any]], None],
) -> Path:
    """Direct chunked HTTP streamer fallback for raw media URLs."""
    headers = {'User-Agent': DEFAULT_USER_AGENT, 'Referer': referer}
    with requests.get(stream_url, headers=headers, stream=True, timeout=30, allow_redirects=True) as resp:
        resp.raise_for_status()
        total = int(resp.headers.get('Content-Length') or 0)
        safe_title = re.sub(r'[\\/:*?"<>|]+', '_', title_hint).strip()[:120] or 'video'
        ext = os.path.splitext(urlparse(stream_url).path)[1] or '.mp4'
        if len(ext) > 6 or not ext.startswith('.'):
            ext = '.mp4'
        out_path = dest_dir / f'{safe_title}{ext}'

        downloaded = 0
        start_time = time.time()
        last_report = 0.0
        with open(out_path, 'wb') as fh:
            for chunk in resp.iter_content(chunk_size=1024 * 128):
                if not chunk:
                    continue
                fh.write(chunk)
                downloaded += len(chunk)
                now = time.time()
                if now - last_report >= 0.4:
                    elapsed = max(now - start_time, 0.1)
                    speed_bps = downloaded / elapsed
                    pct = (downloaded / total * 100.0) if total > 0 else 0.0
                    eta = ((total - downloaded) / speed_bps) if (total > 0 and speed_bps > 0) else 0
                    progress_cb({
                        'status': 'downloading',
                        'progress': round(min(pct, 99.0), 1),
                        'downloaded_bytes': downloaded,
                        'total_bytes': total,
                        'speed': f'{format_bytes(speed_bps)}/s',
                        'eta': format_duration(eta) if eta else 'Streaming...',
                        'stage_message': 'Direct HTTP Stream Downloading...',
                    })
                    last_report = now
        return out_path


def _find_downloaded_file(dest_dir: Path) -> Path | None:
    """Locate the final downloaded media file inside a job's output directory."""
    files = [
        p for p in dest_dir.iterdir()
        if p.is_file() and not p.name.endswith(('.part', '.ytdl', '.temp'))
    ]
    if not files:
        return None
    files.sort(key=lambda p: p.stat().st_size, reverse=True)
    return files[0]


def download_media(
    job_id: str,
    url: str,
    format_choice: str = 'best_mp4',
    browser_cookies: str = 'none',
    cookie_file: str | None = None,
    progress_cb: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Execute full multi-algorithm download pipeline for a given job."""
    cb = progress_cb or (lambda _: None)
    dest_dir = Path(settings.DOWNLOADS_ROOT) / str(job_id)
    dest_dir.mkdir(parents=True, exist_ok=True)

    clean_url = url.strip()
    if not clean_url.startswith(('http://', 'https://')):
        clean_url = 'https://' + clean_url

    fmt_selector, postprocessors, merge_format = _format_selector_for_choice(format_choice)
    last_hook_update = {'ts': 0.0}

    def ydl_progress_hook(d: dict[str, Any]) -> None:
        status = d.get('status')
        now = time.time()
        if status == 'downloading':
            if now - last_hook_update['ts'] < 0.35:
                return
            last_hook_update['ts'] = now
            downloaded = d.get('downloaded_bytes') or 0
            total = d.get('total_bytes') or d.get('total_bytes_estimate') or 0
            pct = (downloaded / total * 100.0) if total > 0 else 0.0
            speed_val = d.get('speed')
            eta_val = d.get('eta')
            cb({
                'status': 'downloading',
                'progress': round(min(pct, 99.0), 1),
                'downloaded_bytes': int(downloaded),
                'total_bytes': int(total),
                'speed': f'{format_bytes(speed_val)}/s' if speed_val else 'Calculating...',
                'eta': format_duration(eta_val) if eta_val is not None else 'Calculating...',
                'stage_message': 'Downloading video & audio streams...',
            })
        elif status == 'finished':
            cb({
                'status': 'merging',
                'progress': 96.0,
                'speed': '',
                'eta': 'Finalizing',
                'stage_message': 'Processing & merging with FFmpeg...',
            })

    def postprocessor_hook(d: dict[str, Any]) -> None:
        if d.get('status') == 'started':
            cb({
                'status': 'merging',
                'progress': 98.0,
                'stage_message': f'FFmpeg post-processing ({d.get("postprocessor", "Merge")})...',
            })

    strategies: list[tuple[str, str, dict[str, Any], dict[str, str] | None]] = []
    if is_youtube_url(clean_url):
        for label, ext_args in YOUTUBE_CLIENT_STRATEGIES:
            strategies.append((label, clean_url, ext_args, None))
    else:
        strategies.append(('Universal yt-dlp Extractor', clean_url, {}, None))

    last_err: Exception | None = None

    for algo_label, target_url, ext_args, extra_headers in strategies:
        cb({
            'status': 'extracting',
            'algorithm_used': algo_label,
            'stage_message': f'Running {algo_label}...',
        })
        opts = _build_base_ydl_opts(
            browser_cookies=browser_cookies,
            cookie_file=cookie_file,
            extra_headers=extra_headers,
            extractor_args=ext_args or None,
        )
        opts.update({
            'format': fmt_selector,
            'outtmpl': str(dest_dir / '%(title).150s.%(ext)s'),
            'progress_hooks': [ydl_progress_hook],
            'postprocessor_hooks': [postprocessor_hook],
        })
        if merge_format:
            opts['merge_output_format'] = merge_format
        if postprocessors:
            opts['postprocessors'] = postprocessors

        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(target_url, download=True)
                if 'entries' in info and info['entries']:
                    entries = [e for e in info['entries'] if e]
                    info = entries[0] if entries else info

                final_file = _find_downloaded_file(dest_dir)
                if final_file and final_file.exists():
                    return {
                        'title': info.get('title') or final_file.stem,
                        'thumbnail': info.get('thumbnail') or '',
                        'platform': detect_platform(clean_url, info),
                        'algorithm_used': algo_label,
                        'file_path': str(final_file),
                        'file_name': final_file.name,
                        'file_size': final_file.stat().st_size,
                    }
        except Exception as exc:
            last_err = exc
            for leftover in dest_dir.glob('*'):
                try:
                    leftover.unlink()
                except OSError:
                    pass
            continue

    if not is_youtube_url(clean_url):
        try:
            cb({
                'status': 'extracting',
                'algorithm_used': 'HTML5 Stream Sniffer',
                'stage_message': 'Scanning webpage HTML & scripts for hidden video streams...',
            })
            sniffed = sniff_webpage_streams(clean_url)
            candidates = sniffed.get('candidates') or []
            for stream_url in (candidates[:3] + (sniffed.get('iframes') or [])[:2]):
                try:
                    opts = _build_base_ydl_opts(
                        browser_cookies=browser_cookies,
                        cookie_file=cookie_file,
                        extra_headers={'Referer': sniffed['referer']},
                    )
                    opts.update({
                        'format': fmt_selector,
                        'outtmpl': str(dest_dir / '%(title).150s.%(ext)s'),
                        'progress_hooks': [ydl_progress_hook],
                        'postprocessor_hooks': [postprocessor_hook],
                    })
                    if merge_format:
                        opts['merge_output_format'] = merge_format
                    if postprocessors:
                        opts['postprocessors'] = postprocessors
                    with yt_dlp.YoutubeDL(opts) as ydl:
                        info = ydl.extract_info(stream_url, download=True)
                        final_file = _find_downloaded_file(dest_dir)
                        if final_file and final_file.exists():
                            return {
                                'title': sniffed['title'] or info.get('title') or final_file.stem,
                                'thumbnail': sniffed['thumbnail'] or info.get('thumbnail') or '',
                                'platform': detect_platform(clean_url),
                                'algorithm_used': 'HTML5 Stream Sniffer + yt-dlp',
                                'file_path': str(final_file),
                                'file_name': final_file.name,
                                'file_size': final_file.stat().st_size,
                            }
                except Exception:
                    pass

                if not any(ext in stream_url.lower() for ext in ('.m3u8', '.mpd')):
                    try:
                        cb({
                            'status': 'downloading',
                            'algorithm_used': 'Direct HTTP Chunked Streamer',
                            'stage_message': 'Downloading direct media stream...',
                        })
                        out_file = _direct_http_download(
                            stream_url=stream_url,
                            referer=sniffed['referer'],
                            dest_dir=dest_dir,
                            title_hint=sniffed['title'],
                            progress_cb=cb,
                        )
                        if out_file.exists() and out_file.stat().st_size > 1024:
                            return {
                                'title': sniffed['title'],
                                'thumbnail': sniffed['thumbnail'],
                                'platform': detect_platform(clean_url),
                                'algorithm_used': 'Direct HTTP Chunked Streamer',
                                'file_path': str(out_file),
                                'file_name': out_file.name,
                                'file_size': out_file.stat().st_size,
                            }
                    except Exception:
                        continue
        except Exception as sniff_err:
            last_err = sniff_err

    raise ExtractionError(str(last_err) if last_err else 'All download algorithms failed for this URL.')
