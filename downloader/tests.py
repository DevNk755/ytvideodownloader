import json
import tempfile
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from .engine import (
    ExtractionError,
    _format_selector_for_choice,
    build_quality_options,
    detect_platform,
    detect_playlist_url,
    download_playlist,
    format_bytes,
    format_duration,
    is_youtube_url,
    sniff_webpage_streams,
)
from .models import DownloadJob


class EngineUnitTests(TestCase):
    def test_youtube_url_detection(self):
        self.assertTrue(is_youtube_url('https://www.youtube.com/watch?v=dQw4w9WgXcQ'))
        self.assertTrue(is_youtube_url('https://youtu.be/dQw4w9WgXcQ'))
        self.assertTrue(is_youtube_url('https://m.youtube.com/shorts/abc123'))
        self.assertFalse(is_youtube_url('https://vimeo.com/123456'))

    def test_playlist_url_detection(self):
        self.assertEqual(
            detect_playlist_url('https://www.youtube.com/playlist?list=PL12345'),
            (True, True),
        )
        self.assertEqual(
            detect_playlist_url('https://www.youtube.com/watch?v=abc&list=PL12345'),
            (False, True),
        )
        self.assertEqual(
            detect_playlist_url('https://www.youtube.com/watch?v=abc'),
            (False, False),
        )

    def test_download_playlist_packages_zip(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            with override_settings(DOWNLOADS_ROOT=Path(tmpdir)):
                entries = [
                    {'url': 'https://www.youtube.com/watch?v=v1', 'title': 'First Video'},
                    {'url': 'https://www.youtube.com/watch?v=v2', 'title': 'Unavailable Video'},
                    {'url': 'https://www.youtube.com/watch?v=v3', 'title': 'Third Video'},
                ]

                def fake_download_media(job_id, url, **kwargs):
                    item_dir = Path(tmpdir) / job_id
                    item_dir.mkdir(parents=True, exist_ok=True)
                    if 'v2' in url:
                        raise ExtractionError('Private video')
                    f = item_dir / ('first.mp4' if 'v1' in url else 'third.mp4')
                    f.write_bytes(b'fake-mp4-data')
                    return {
                        'title': 'First Video' if 'v1' in url else 'Third Video',
                        'thumbnail': '',
                        'platform': 'YouTube',
                        'algorithm_used': 'YouTube EJS + Default Client',
                        'file_path': str(f),
                        'file_name': f.name,
                        'file_size': f.stat().st_size,
                    }

                with patch('downloader.engine.download_media', side_effect=fake_download_media):
                    res = download_playlist(
                        job_id='pl-test',
                        url='https://www.youtube.com/playlist?list=PL123',
                        selected_entries=entries,
                        playlist_title='My Study Playlist',
                    )

                zip_path = Path(res['file_path'])
                self.assertTrue(zip_path.exists())
                self.assertEqual(zip_path.name, 'My Study Playlist.zip')
                self.assertIn('2/3 videos', res['algorithm_used'])
                with zipfile.ZipFile(zip_path, 'r') as zf:
                    names = zf.namelist()
                    self.assertEqual(names, ['001 - First Video.mp4', '003 - Third Video.mp4'])

    def test_platform_detection(self):
        self.assertEqual(detect_platform('https://youtu.be/abc'), 'YouTube')
        self.assertEqual(detect_platform('https://www.instagram.com/reel/xyz/'), 'Instagram')
        self.assertEqual(detect_platform('https://x.com/user/status/123'), 'X (Twitter)')
        self.assertEqual(detect_platform('https://example.com/video.mp4', {'extractor_key': 'Youtube'}), 'Youtube')

    def test_format_helpers(self):
        self.assertEqual(format_duration(65), '1:05')
        self.assertEqual(format_duration(3661), '1:01:01')
        self.assertEqual(format_duration(None), 'Live / Unknown')
        self.assertEqual(format_bytes(1024), '1.0 KB')
        self.assertEqual(format_bytes(1024 * 1024 * 2), '2.00 MB')

    def test_build_quality_options(self):
        mock_info = {
            'duration': 60,
            'formats': [
                {'format_id': '140', 'ext': 'm4a', 'vcodec': 'none', 'acodec': 'mp4a', 'abr': 128, 'filesize': 1_000_000},
                {'format_id': '137', 'ext': 'mp4', 'vcodec': 'avc1', 'acodec': 'none', 'height': 1080, 'fps': 30, 'tbr': 2000, 'filesize': 4_000_000},
                {'format_id': '18', 'ext': 'mp4', 'vcodec': 'avc1', 'acodec': 'mp4a', 'height': 360, 'fps': 30, 'tbr': 500, 'filesize': 1_500_000},
            ],
        }
        options = build_quality_options(mock_info)
        by_id = {item['id']: item for item in options['video_presets']}
        self.assertIn('best_mp4', by_id)
        self.assertIn('height_1080', by_id)
        self.assertIn('height_360', by_id)
        self.assertEqual(by_id['best_mp4']['size_bytes'], 5_000_000)
        self.assertEqual(by_id['height_1080']['size_bytes'], 5_000_000)
        self.assertEqual([a['id'] for a in options['audio_presets']], ['audio_mp3', 'audio_m4a'])
        self.assertEqual(options['audio_presets'][1]['size_bytes'], 1_000_000)
        self.assertEqual(len(options['raw_formats']), 3)

    def test_format_selector_mapping(self):
        fmt_mp3, pp_mp3, merge_mp3 = _format_selector_for_choice('audio_mp3')
        self.assertEqual(fmt_mp3, 'bestaudio/best')
        self.assertIsNone(merge_mp3)
        self.assertTrue(len(pp_mp3) > 0)

        fmt_720, pp_720, merge_720 = _format_selector_for_choice('height_720')
        self.assertIn('height<=720', fmt_720)
        self.assertEqual(pp_720, [])
        self.assertEqual(merge_720, 'mp4')

    @patch('downloader.engine.requests.get')
    def test_webpage_stream_sniffer(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.headers = {'Content-Type': 'text/html; charset=utf-8'}
        mock_resp.text = '''
        <html>
          <head>
            <title>Sample Video Page</title>
            <meta property="og:image" content="https://cdn.example.com/thumb.jpg" />
          </head>
          <body>
            <video controls><source src="/media/movie_1080p.mp4" type="video/mp4"></video>
            <script>var stream = "https:\\/\\/cdn.example.com\\/hls\\/master.m3u8?token=abc";</script>
          </body>
        </html>
        '''
        mock_resp.raise_for_status = MagicMock()
        mock_get.return_value = mock_resp

        result = sniff_webpage_streams('https://example.com/watch')
        self.assertEqual(result['title'], 'Sample Video Page')
        self.assertEqual(result['thumbnail'], 'https://cdn.example.com/thumb.jpg')
        self.assertIn('https://example.com/media/movie_1080p.mp4', result['candidates'])
        self.assertIn('https://cdn.example.com/hls/master.m3u8?token=abc', result['candidates'])


class ViewIntegrationTests(TestCase):
    def setUp(self):
        self.client = Client()

    def test_index_page_renders(self):
        resp = self.client.get(reverse('downloader:index'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'OmniFetch')
        self.assertContains(resp, 'Fetch Qualities')
        self.assertContains(resp, 'themeToggleBtn')
        self.assertContains(resp, 'playlistModeCheckbox')
        self.assertContains(resp, 'playlistCard')

    def test_analyze_requires_url(self):
        resp = self.client.post(
            reverse('downloader:api_analyze'),
            data=json.dumps({'url': ''}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 400)

    def test_download_requires_url(self):
        resp = self.client.post(
            reverse('downloader:api_download'),
            data=json.dumps({'url': ''}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 400)

    @patch('downloader.views.analyze_url')
    def test_analyze_returns_metadata(self, mock_analyze):
        mock_analyze.return_value = {
            'url': 'https://www.youtube.com/watch?v=jNQXAC9IVRw',
            'title': 'Me at the zoo',
            'platform': 'YouTube',
            'duration': '0:19',
            'video_presets': [{'id': 'best_mp4', 'label': 'Best Quality (Auto MP4)', 'ext': 'MP4', 'size_text': '1.0 MB'}],
            'audio_presets': [],
            'raw_formats': [],
        }
        resp = self.client.post(
            reverse('downloader:api_analyze'),
            data=json.dumps({'url': 'https://www.youtube.com/watch?v=jNQXAC9IVRw'}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertTrue(body['ok'])
        self.assertEqual(body['data']['title'], 'Me at the zoo')

    def test_ephemeral_download_does_not_save_history(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            with override_settings(DOWNLOADS_ROOT=Path(tmpdir), COOKIES_ROOT=Path(tmpdir) / '_cookies'):
                with patch('downloader.views.threading.Thread') as mock_thread:
                    resp = self.client.post(
                        reverse('downloader:api_download'),
                        data=json.dumps({'url': 'https://example.com/v.mp4', 'title': 'Test Clip'}),
                        content_type='application/json',
                    )
                self.assertEqual(resp.status_code, 200)
                job_id = resp.json()['job']['id']
                self.assertEqual(DownloadJob.objects.count(), 0)
                mock_thread.assert_called_once()

                status_resp = self.client.get(reverse('downloader:api_status', args=[job_id]))
                self.assertEqual(status_resp.status_code, 200)
                self.assertEqual(status_resp.json()['job']['title'], 'Test Clip')

                del_resp = self.client.post(reverse('downloader:api_delete', args=[job_id]))
                self.assertEqual(del_resp.status_code, 200)

                missing_resp = self.client.get(reverse('downloader:api_status', args=[job_id]))
                self.assertEqual(missing_resp.status_code, 404)

    def test_cookie_upload_and_clear(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            with override_settings(COOKIES_ROOT=Path(tmpdir)):
                fake_file = SimpleUploadedFile('cookies.txt', b'# Netscape HTTP Cookie File\n')
                up_resp = self.client.post(reverse('downloader:api_upload_cookies'), {'cookies_file': fake_file})
                self.assertEqual(up_resp.status_code, 200)
                self.assertTrue(up_resp.json()['ok'])

                clr_resp = self.client.post(reverse('downloader:api_clear_cookies'))
                self.assertEqual(clr_resp.status_code, 200)
