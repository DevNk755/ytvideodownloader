"""
Multi-Algorithm Video Extraction & Download Engine.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import time
import zipfile
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, urljoin, urlparse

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


def detect_playlist_url(url: str) -> tuple[bool, bool]:
    """
    Inspect URL query/path for playlist markers.
    Returns (is_explicit_playlist, has_list_param).
    """
    parsed = urlparse(url)
    qs = parse_qs(parsed.query)
    list_id = (qs.get('list') or [''])[0].strip()
    has_list = bool(list_id)
    is_explicit = ('/playlist' in parsed.path.lower() and has_list)
    return is_explicit, has_list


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
    """Human-readable byte formatter showing accurate MB/KB values."""
    if not num_bytes or num_bytes <= 0:
        return ''
    size = float(num_bytes)
    if size < 1024:
        return f'{int(size)} B'
    if size < 1024 * 1024:
        return f'{size / 1024.0:.1f} KB'
    if size < 1024 * 1024 * 1024:
        return f'{size / (1024.0 * 1024.0):.2f} MB'
    return f'{size / (1024.0 * 1024.0 * 1024.0):.2f} GB'


def _estimate_stream_bytes(fmt: dict[str, Any], duration: float | int | None) -> int:
    """Return exact filesize if known, otherwise filesize_approx, else bitrate*duration estimate."""
    direct = fmt.get('filesize') or fmt.get('filesize_approx')
    if direct and direct > 0:
        return int(direct)
    tbr = fmt.get('tbr') or 0
    if tbr and duration and duration > 0:
        return int((float(tbr) * 1000.0 / 8.0) * float(duration))
    return 0


def _predict_selector_bytes(
    ydl: yt_dlp.YoutubeDL,
    formats: list[dict[str, Any]],
    fmt_selector: str,
    duration: float | int | None,
) -> tuple[int, list[dict[str, Any]]]:
    """
    Use yt-dlp's own format selector in memory to determine the exact stream(s)
    that will be downloaded and compute the exact combined byte size.
    """
    try:
        eval_formats = [
            f if f.get('url') else {**f, 'url': 'https://placeholder.invalid'}
            for f in formats
        ]
        selector = ydl.build_format_selector(fmt_selector)
        matches = list(selector({'formats': eval_formats, 'incomplete_formats': False}))
        if not matches:
            return 0, []
        chosen = matches[0]
        parts = chosen.get('requested_formats') or [chosen]
        total_bytes = sum(_estimate_stream_bytes(part, duration) for part in parts)
        return total_bytes, parts
    except Exception:
        return 0, []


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

    if format_choice.startswith('raw_single:'):
        raw_id = format_choice.split(':', 1)[1]
        return raw_id, [], None

    if format_choice.startswith('raw:'):
        raw_id = format_choice.split(':', 1)[1]
        fmt = f'{raw_id}+bestaudio/{raw_id}' if has_ffmpeg else raw_id
        return fmt, [], ('mp4' if has_ffmpeg else None)

    if has_ffmpeg:
        return 'bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best[ext=mp4]/best', [], 'mp4'
    return 'best[ext=mp4]/best', [], None


def build_quality_options(info: dict[str, Any]) -> dict[str, Any]:
    """
    Categorize extracted streams into clean presets + raw formats, computing the
    actual combined download size (MB/KB) for every single option using yt-dlp's
    exact format selector.
    """
    formats = info.get('formats') or []
    duration = info.get('duration')
    has_ffmpeg = bool(get_ffmpeg_executable())
    ydl = yt_dlp.YoutubeDL({'quiet': True, 'no_warnings': True})

    # Discover distinct playable heights
    available_heights: dict[int, dict[str, Any]] = {}
    for f in formats:
        vcodec = f.get('vcodec') or 'none'
        acodec = f.get('acodec') or 'none'
        height = f.get('height') or 0
        has_video = vcodec != 'none'
        has_audio = acodec != 'none'
        if has_video and height and (has_audio or has_ffmpeg):
            fps = f.get('fps') or 0
            existing = available_heights.get(height)
            if not existing or fps > existing['fps']:
                available_heights[height] = {'fps': fps}

    # Build height presets with exact predicted download bytes
    height_presets: list[dict[str, Any]] = []
    for h in sorted(available_heights.keys(), reverse=True):
        choice_id = f'height_{h}'
        fmt_sel, _, _ = _format_selector_for_choice(choice_id)
        pred_bytes, parts = _predict_selector_bytes(ydl, formats, fmt_sel, duration)
        fps = available_heights[h]['fps']
        tag = ''
        if h >= 2160:
            tag = '4K UHD'
        elif h >= 1440:
            tag = '2K QHD'
        elif h >= 1080:
            tag = 'Full HD'
        elif h >= 720:
            tag = 'HD'
        fps_note = f' {int(fps)}fps' if fps and int(fps) >= 50 else ''
        height_presets.append({
            'id': choice_id,
            'label': f'{h}p{fps_note} MP4',
            'badge': tag,
            'ext': 'MP4',
            'size_bytes': pred_bytes,
            'size_text': format_bytes(pred_bytes) or 'Size unavailable',
        })

    # Compute exact download bytes for Best Quality (Auto MP4)
    best_sel, _, _ = _format_selector_for_choice('best_mp4')
    best_bytes, best_parts = _predict_selector_bytes(ydl, formats, best_sel, duration)
    if not best_bytes and height_presets:
        best_bytes = height_presets[0]['size_bytes']
    best_res_badge = ''
    for p in best_parts:
        if p.get('height'):
            best_res_badge = f"{p['height']}p"
            break

    video_presets: list[dict[str, Any]] = [
        {
            'id': 'best_mp4',
            'label': 'Best Quality (Auto MP4)',
            'badge': best_res_badge,
            'ext': 'MP4',
            'size_bytes': best_bytes,
            'size_text': format_bytes(best_bytes) or format_bytes(info.get('filesize') or info.get('filesize_approx')) or 'Size unavailable',
        },
        *height_presets,
    ]

    # Compute exact download bytes for Audio presets
    mp3_sel, _, _ = _format_selector_for_choice('audio_mp3')
    mp3_dl_bytes, _ = _predict_selector_bytes(ydl, formats, mp3_sel, duration)
    # Transcoded MP3 @ 192kbps output size estimate vs source stream downloaded
    mp3_out_bytes = int((192.0 * 1000.0 / 8.0) * float(duration)) if duration else 0
    mp3_display_bytes = mp3_dl_bytes or mp3_out_bytes

    m4a_sel, _, _ = _format_selector_for_choice('audio_m4a')
    m4a_bytes, _ = _predict_selector_bytes(ydl, formats, m4a_sel, duration)

    audio_presets: list[dict[str, Any]] = [
        {
            'id': 'audio_mp3',
            'label': 'MP3 Audio (192 kbps)',
            'badge': 'MP3',
            'ext': 'MP3',
            'size_bytes': mp3_display_bytes,
            'size_text': format_bytes(mp3_display_bytes) or 'Size unavailable',
        },
        {
            'id': 'audio_m4a',
            'label': 'M4A / AAC Audio',
            'badge': 'AAC',
            'ext': 'M4A',
            'size_bytes': m4a_bytes,
            'size_text': format_bytes(m4a_bytes) or 'Size unavailable',
        },
    ]

    # Raw formats with exact single-stream or video+audio merged MB
    raw_formats: list[dict[str, Any]] = []
    best_audio_bytes, _ = _predict_selector_bytes(ydl, formats, 'bestaudio/best', duration)
    for f in formats:
        fmt_id = str(f.get('format_id') or '')
        if not fmt_id:
            continue
        vcodec = f.get('vcodec') or 'none'
        acodec = f.get('acodec') or 'none'
        if vcodec == 'none' and acodec == 'none':
            continue
        ext = f.get('ext') or 'mp4'
        height = f.get('height') or 0
        has_video = vcodec != 'none'
        has_audio = acodec != 'none'
        stream_bytes = _estimate_stream_bytes(f, duration)

        is_video_only = has_video and not has_audio
        if is_video_only and has_ffmpeg:
            total_raw_bytes = stream_bytes + best_audio_bytes if stream_bytes else 0
            raw_choice_id = f'raw:{fmt_id}'
            kind = 'Video + Auto Audio'
        elif not has_video and has_audio:
            total_raw_bytes = stream_bytes
            raw_choice_id = f'raw_single:{fmt_id}'
            kind = 'Audio Only'
        else:
            total_raw_bytes = stream_bytes
            raw_choice_id = f'raw_single:{fmt_id}'
            kind = 'Video + Audio'

        res_text = f'{height}p' if height else (f.get('abr') and f'{int(f["abr"])}kbps' or 'Stream')
        raw_formats.append({
            'id': raw_choice_id,
            'label': f'{res_text} · {ext.upper()} ({kind})',
            'badge': fmt_id,
            'ext': ext.upper(),
            'kind': kind,
            'size_bytes': total_raw_bytes,
            'size_text': format_bytes(total_raw_bytes) or 'Size unavailable',
            'is_video_only': is_video_only,
        })
        if len(raw_formats) >= 35:
            break

    return {
        'video_presets': video_presets,
        'audio_presets': audio_presets,
        'raw_formats': list(reversed(raw_formats)),
    }


def analyze_playlist(
    url: str,
    browser_cookies: str = 'none',
    cookie_file: str | None = None,
) -> dict[str, Any]:
    """
    Extract playlist metadata and all video entries rapidly using extract_flat.
    """
    clean_url = url.strip()
    if not clean_url.startswith(('http://', 'https://')):
        clean_url = 'https://' + clean_url

    strategies: list[tuple[str, dict[str, Any]]] = (
        YOUTUBE_CLIENT_STRATEGIES if is_youtube_url(clean_url) else [('Universal yt-dlp Playlist Extractor', {})]
    )

    last_err: Exception | None = None
    for label, ext_args in strategies:
        opts = _build_base_ydl_opts(
            browser_cookies=browser_cookies,
            cookie_file=cookie_file,
            extractor_args=ext_args or None,
        )
        opts.update({
            'noplaylist': False,
            'extract_flat': 'in_playlist',
            'ignoreerrors': True,
        })
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(clean_url, download=False)
                if not info or 'entries' not in info:
                    continue
                raw_entries = [e for e in (info.get('entries') or []) if e]
                if not raw_entries:
                    continue

                entries: list[dict[str, Any]] = []
                skipped = 0
                for idx, entry in enumerate(raw_entries, start=1):
                    title = (entry.get('title') or '').strip()
                    vid = (entry.get('id') or '').strip()
                    entry_url = (entry.get('url') or entry.get('webpage_url') or '').strip()
                    if title in ('[Private video]', '[Deleted video]') or (not entry_url and not vid):
                        skipped += 1
                        continue
                    if not entry_url.startswith(('http://', 'https://')):
                        entry_url = f'https://www.youtube.com/watch?v={vid}'
                    thumb = entry.get('thumbnail') or ''
                    if not thumb and entry.get('thumbnails'):
                        thumb = entry['thumbnails'][-1].get('url') or ''
                    if not thumb and vid and is_youtube_url(clean_url):
                        thumb = f'https://i.ytimg.com/vi/{vid}/hqdefault.jpg'

                    entries.append({
                        'index': len(entries) + 1,
                        'id': vid or str(idx),
                        'title': title or f'Video {idx}',
                        'url': entry_url,
                        'duration': format_duration(entry.get('duration')),
                        'thumbnail': thumb,
                    })

                if not entries:
                    raise ExtractionError('No downloadable videos found in this playlist.')

                playlist_thumb = info.get('thumbnail') or ''
                if not playlist_thumb and info.get('thumbnails'):
                    playlist_thumb = info['thumbnails'][-1].get('url') or ''
                if not playlist_thumb:
                    playlist_thumb = entries[0]['thumbnail']

                has_ffmpeg = bool(get_ffmpeg_executable())
                quality_presets = [
                    {'id': 'best_mp4', 'label': 'Best Quality (Auto MP4)', 'ext': 'MP4'},
                    {'id': 'height_1080', 'label': '1080p Full HD (MP4)', 'ext': 'MP4'},
                    {'id': 'height_720', 'label': '720p HD (MP4)', 'ext': 'MP4'},
                    {'id': 'height_480', 'label': '480p (MP4)', 'ext': 'MP4'},
                    {'id': 'height_360', 'label': '360p (MP4)', 'ext': 'MP4'},
                ]
                if not has_ffmpeg:
                    quality_presets = [
                        {'id': 'best_mp4', 'label': 'Best Progressive (MP4)', 'ext': 'MP4'},
                        {'id': 'height_720', 'label': '720p (MP4)', 'ext': 'MP4'},
                        {'id': 'height_360', 'label': '360p (MP4)', 'ext': 'MP4'},
                    ]
                quality_presets.extend([
                    {'id': 'audio_mp3', 'label': 'MP3 Audio (192 kbps)', 'ext': 'MP3'},
                    {'id': 'audio_m4a', 'label': 'M4A / AAC Audio', 'ext': 'M4A'},
                ])

                return {
                    'is_playlist': True,
                    'url': clean_url,
                    'title': info.get('title') or 'YouTube Playlist',
                    'thumbnail': playlist_thumb,
                    'uploader': info.get('uploader') or info.get('channel') or 'YouTube Creator',
                    'platform': f"{detect_platform(clean_url, info)} Playlist",
                    'algorithm': f'{label} (Playlist)',
                    'video_count': len(entries),
                    'skipped_count': skipped,
                    'entries': entries,
                    'playlist_presets': quality_presets,
                    'ffmpeg_ready': has_ffmpeg,
                }
        except ExtractionError:
            raise
        except Exception as exc:
            last_err = exc
            continue

    raise ExtractionError(str(last_err) if last_err else 'Unable to load playlist.')


def analyze_url(
    url: str,
    browser_cookies: str = 'none',
    cookie_file: str | None = None,
    playlist_mode: str = 'auto',
) -> dict[str, Any]:
    """Run the multi-algorithm inspection pipeline on a URL without downloading."""
    clean_url = url.strip()
    if not clean_url.startswith(('http://', 'https://')):
        clean_url = 'https://' + clean_url

    is_explicit_pl, has_list = detect_playlist_url(clean_url)
    if playlist_mode == 'playlist' or (playlist_mode == 'auto' and is_explicit_pl):
        return analyze_playlist(clean_url, browser_cookies=browser_cookies, cookie_file=cookie_file)

    try:
        info, algorithm, _ = _extract_with_ytdlp(
            clean_url,
            browser_cookies=browser_cookies,
            cookie_file=cookie_file,
        )
        categorized = build_quality_options(info)
        return {
            'is_playlist': False,
            'has_playlist': has_list,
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
                # Probe Content-Length via HEAD so direct streams also show actual MB when available
                head_size = 0
                try:
                    head_resp = requests.head(
                        candidates[0],
                        headers={'User-Agent': DEFAULT_USER_AGENT, 'Referer': sniffed['referer']},
                        timeout=8,
                        allow_redirects=True,
                    )
                    head_size = int(head_resp.headers.get('Content-Length') or 0)
                except Exception:
                    pass
                size_str = format_bytes(head_size) or 'Size unavailable'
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
                            'label': 'Direct Video Stream',
                            'badge': 'MP4',
                            'ext': 'MP4',
                            'size_bytes': head_size,
                            'size_text': size_str,
                        }
                    ],
                    'audio_presets': [
                        {
                            'id': 'audio_mp3',
                            'label': 'Extract Audio (MP3)',
                            'badge': 'MP3',
                            'ext': 'MP3',
                            'size_bytes': 0,
                            'size_text': 'Converted from stream',
                        }
                    ],
                    'raw_formats': [],
                }
        except Exception:
            pass

        raise ExtractionError(f'Unable to extract video from this URL. Details: {ytdlp_err}')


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


def download_playlist(
    job_id: str,
    url: str,
    format_choice: str = 'best_mp4',
    selected_entries: list[dict[str, str]] | None = None,
    playlist_title: str = '',
    browser_cookies: str = 'none',
    cookie_file: str | None = None,
    progress_cb: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """
    Download an entire YouTube (or supported) playlist cleanly, skipping any
    unavailable items, and package all downloaded files in order into a .zip
    for reliable single-click / automatic browser saving.
    """
    cb = progress_cb or (lambda _: None)
    dest_dir = Path(settings.DOWNLOADS_ROOT) / str(job_id)
    dest_dir.mkdir(parents=True, exist_ok=True)

    cb({
        'status': 'extracting',
        'algorithm_used': 'Playlist Pipeline',
        'stage_message': 'Loading playlist entries...',
    })

    playlist_thumb = ''
    if selected_entries:
        entries = selected_entries
        resolved_title = playlist_title or 'Playlist'
    else:
        meta = analyze_playlist(url, browser_cookies=browser_cookies, cookie_file=cookie_file)
        entries = meta['entries']
        resolved_title = playlist_title or meta['title']
        playlist_thumb = meta.get('thumbnail') or ''

    total_count = len(entries)
    if total_count == 0:
        raise ExtractionError('No videos selected in playlist.')

    safe_pl_name = re.sub(r'[\\/:*?"<>|]+', '_', resolved_title).strip()[:100] or 'YouTube_Playlist'
    zip_path = dest_dir / f'{safe_pl_name}.zip'

    completed_count = 0
    skipped_count = 0
    cumulative_bytes = 0

    with zipfile.ZipFile(zip_path, mode='w', compression=zipfile.ZIP_STORED) as zf:
        for idx, entry in enumerate(entries, start=1):
            item_url = (entry.get('url') or '').strip()
            item_title = (entry.get('title') or f'Video {idx}').strip()
            if not item_url:
                skipped_count += 1
                continue

            base_pct = ((idx - 1) / total_count) * 94.0
            span_pct = (1.0 / total_count) * 94.0

            def item_cb(upd: dict[str, Any]) -> None:
                item_pct = float(upd.get('progress') or 0.0)
                overall_pct = min(94.0, base_pct + (item_pct / 100.0) * span_pct)
                item_dl = int(upd.get('downloaded_bytes') or 0)
                cb({
                    'status': 'downloading',
                    'progress': round(overall_pct, 1),
                    'downloaded_bytes': cumulative_bytes + item_dl,
                    'total_bytes': 0,
                    'speed': upd.get('speed') or '',
                    'eta': f'{idx}/{total_count}',
                    'algorithm_used': upd.get('algorithm_used') or 'Playlist Pipeline',
                    'stage_message': f'Video {idx} of {total_count}: {item_title[:70]}',
                })

            cb({
                'status': 'downloading',
                'progress': round(base_pct, 1),
                'downloaded_bytes': cumulative_bytes,
                'eta': f'{idx}/{total_count}',
                'stage_message': f'Video {idx} of {total_count}: {item_title[:70]}',
            })

            item_job_id = f'{job_id}/item_{idx:03d}'
            try:
                res = download_media(
                    job_id=item_job_id,
                    url=item_url,
                    format_choice=format_choice,
                    browser_cookies=browser_cookies,
                    cookie_file=cookie_file,
                    progress_cb=item_cb,
                )
                item_file = Path(res['file_path'])
                if item_file.exists():
                    safe_item_title = re.sub(r'[\\/:*?"<>|]+', '_', res['title'] or item_title).strip()[:120] or f'video_{idx}'
                    arc_name = f'{idx:03d} - {safe_item_title}{item_file.suffix}'
                    zf.write(item_file, arcname=arc_name)
                    cumulative_bytes += item_file.stat().st_size
                    completed_count += 1
                    if not playlist_thumb and res.get('thumbnail'):
                        playlist_thumb = res['thumbnail']
            except Exception:
                skipped_count += 1
            finally:
                item_dir = Path(settings.DOWNLOADS_ROOT) / item_job_id
                if item_dir.exists():
                    shutil.rmtree(item_dir, ignore_errors=True)

    if completed_count == 0 or not zip_path.exists():
        raise ExtractionError('Could not download any videos from this playlist.')

    cb({
        'status': 'merging',
        'progress': 98.0,
        'stage_message': f'Finalized ZIP ({completed_count}/{total_count} videos)...',
    })

    algo_note = f'Playlist ZIP ({completed_count}/{total_count} videos'
    if skipped_count:
        algo_note += f', {skipped_count} skipped'
    algo_note += ')'

    return {
        'title': resolved_title,
        'thumbnail': playlist_thumb,
        'platform': 'YouTube Playlist' if is_youtube_url(url) else 'Playlist',
        'algorithm_used': algo_note,
        'file_path': str(zip_path),
        'file_name': zip_path.name,
        'file_size': zip_path.stat().st_size,
    }
