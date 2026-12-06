(() => {
    const themeToggleBtn = document.getElementById('themeToggleBtn');
    const urlForm = document.getElementById('urlForm');
    const urlInput = document.getElementById('videoUrlInput');
    const clearUrlBtn = document.getElementById('clearUrlBtn');
    const pasteUrlBtn = document.getElementById('pasteUrlBtn');
    const playlistModeCheckbox = document.getElementById('playlistModeCheckbox');
    const analyzeBtn = document.getElementById('analyzeBtn');
    const analyzeSpinner = document.getElementById('analyzeSpinner');
    const analyzeBtnText = document.getElementById('analyzeBtnText');
    const quickDownloadBtn = document.getElementById('quickDownloadBtn');
    const quickSpinner = document.getElementById('quickSpinner');
    const quickBtnText = document.getElementById('quickBtnText');
    const browserCookiesSelect = document.getElementById('browserCookiesSelect');
    const cookiesFileInput = document.getElementById('cookiesFileInput');
    const uploadCookiesBtn = document.getElementById('uploadCookiesBtn');
    const clearCookiesBtn = document.getElementById('clearCookiesBtn');
    const cookieStatusText = document.getElementById('cookieStatusText');

    const errorBanner = document.getElementById('errorBanner');
    const errorMessage = document.getElementById('errorMessage');
    const closeErrorBtn = document.getElementById('closeErrorBtn');

    const previewCard = document.getElementById('previewCard');
    const playlistDetectedBar = document.getElementById('playlistDetectedBar');
    const loadFullPlaylistBtn = document.getElementById('loadFullPlaylistBtn');
    const previewThumb = document.getElementById('previewThumb');
    const previewDuration = document.getElementById('previewDuration');
    const previewPlatform = document.getElementById('previewPlatform');
    const previewAlgorithm = document.getElementById('previewAlgorithm');
    const previewTitle = document.getElementById('previewTitle');
    const previewUploader = document.getElementById('previewUploader');
    const previewViews = document.getElementById('previewViews');
    const tabVideoBtn = document.getElementById('tabVideoBtn');
    const tabAudioBtn = document.getElementById('tabAudioBtn');
    const tabRawBtn = document.getElementById('tabRawBtn');
    const videoPresetsGrid = document.getElementById('videoPresetsGrid');
    const audioPresetsGrid = document.getElementById('audioPresetsGrid');
    const rawFormatsGrid = document.getElementById('rawFormatsGrid');

    // Playlist elements
    const playlistCard = document.getElementById('playlistCard');
    const playlistThumb = document.getElementById('playlistThumb');
    const playlistCountBadge = document.getElementById('playlistCountBadge');
    const playlistPlatform = document.getElementById('playlistPlatform');
    const playlistAlgorithm = document.getElementById('playlistAlgorithm');
    const playlistTitle = document.getElementById('playlistTitle');
    const playlistUploader = document.getElementById('playlistUploader');
    const playlistSkippedNote = document.getElementById('playlistSkippedNote');
    const playlistQualitySelect = document.getElementById('playlistQualitySelect');
    const downloadPlaylistBtn = document.getElementById('downloadPlaylistBtn');
    const playlistSelectAll = document.getElementById('playlistSelectAll');
    const playlistEntriesBody = document.getElementById('playlistEntriesBody');

    // Active Download elements
    const activeDownloadCard = document.getElementById('activeDownloadCard');
    const jobAlgoTag = document.getElementById('jobAlgoTag');
    const jobTitle = document.getElementById('jobTitle');
    const jobStageText = document.getElementById('jobStageText');
    const jobPercent = document.getElementById('jobPercent');
    const jobProgressBar = document.getElementById('jobProgressBar');
    const jobDownloaded = document.getElementById('jobDownloaded');
    const jobSpeed = document.getElementById('jobSpeed');
    const jobEta = document.getElementById('jobEta');
    const jobQualityBadge = document.getElementById('jobQualityBadge');
    const jobCompleteActions = document.getElementById('jobCompleteActions');
    const manualSaveLink = document.getElementById('manualSaveLink');
    const savedFileInfo = document.getElementById('savedFileInfo');
    const toastEl = document.getElementById('toast');

    let currentMeta = null;
    let currentPlaylist = null;
    let activePollTimer = null;

    // Dark Mode Toggle (applies to both html[data-theme] and body.dark-mode)
    function applyTheme(theme) {
        const isDark = theme === 'dark';
        document.documentElement.setAttribute('data-theme', isDark ? 'dark' : 'light');
        document.body.classList.toggle('dark-mode', isDark);
        themeToggleBtn.textContent = isDark ? 'Light Mode' : 'Dark Mode';
    }

    const initialTheme = document.documentElement.getAttribute('data-theme') === 'dark' ? 'dark' : 'light';
    applyTheme(initialTheme);

    themeToggleBtn.addEventListener('click', () => {
        const isCurrentlyDark = document.documentElement.getAttribute('data-theme') === 'dark';
        const nextTheme = isCurrentlyDark ? 'light' : 'dark';
        applyTheme(nextTheme);
        try {
            localStorage.setItem('omnifetch-theme', nextTheme);
        } catch {}
    });

    function getCsrfToken() {
        const input = document.querySelector('input[name="csrfmiddlewaretoken"]');
        if (input) return input.value;
        const match = document.cookie.match(/csrftoken=([^;]+)/);
        return match ? match[1] : '';
    }

    function showToast(msg) {
        toastEl.textContent = msg;
        toastEl.classList.remove('hidden');
        setTimeout(() => toastEl.classList.add('hidden'), 3000);
    }

    function showError(msg) {
        errorMessage.textContent = msg;
        errorBanner.classList.remove('hidden');
    }

    function hideError() {
        errorBanner.classList.add('hidden');
    }

    closeErrorBtn.addEventListener('click', hideError);

    function syncQuickButtonLabel() {
        const val = urlInput.value.trim();
        const looksLikeExplicitPl = /\/playlist\b/i.test(val) && /[?&]list=/i.test(val);
        const plActive = playlistModeCheckbox.checked || looksLikeExplicitPl;
        quickBtnText.textContent = plActive
            ? 'Download Full Playlist (.zip)'
            : 'Direct Download (Best MP4)';
    }

    urlInput.addEventListener('input', () => {
        clearUrlBtn.classList.toggle('hidden', !urlInput.value.trim());
        syncQuickButtonLabel();
    });

    playlistModeCheckbox.addEventListener('change', syncQuickButtonLabel);

    clearUrlBtn.addEventListener('click', () => {
        urlInput.value = '';
        clearUrlBtn.classList.add('hidden');
        syncQuickButtonLabel();
        urlInput.focus();
    });

    pasteUrlBtn.addEventListener('click', async () => {
        try {
            const text = await navigator.clipboard.readText();
            if (text) {
                urlInput.value = text.trim();
                clearUrlBtn.classList.remove('hidden');
                syncQuickButtonLabel();
                showToast('URL pasted.');
            }
        } catch {
            urlInput.focus();
            showToast('Press Ctrl+V to paste URL.');
        }
    });

    // Tab switching
    document.querySelectorAll('.tab-btn').forEach((btn) => {
        btn.addEventListener('click', () => {
            document.querySelectorAll('.tab-btn').forEach((b) => b.classList.remove('active'));
            document.querySelectorAll('.tab-panel').forEach((p) => p.classList.remove('active'));
            btn.classList.add('active');
            document.getElementById(btn.dataset.tab).classList.add('active');
        });
    });

    function setAnalyzing(loading) {
        analyzeBtn.disabled = loading;
        quickDownloadBtn.disabled = loading;
        analyzeSpinner.classList.toggle('hidden', !loading);
        analyzeBtnText.textContent = loading ? 'Fetching...' : 'Fetch Qualities';
    }

    function clearRowSelection() {
        document.querySelectorAll('.format-table tbody tr.row-selected').forEach((row) => {
            row.classList.remove('row-selected');
        });
        document.querySelectorAll('.row-dl-btn').forEach((b) => {
            b.textContent = 'Download';
            b.disabled = false;
        });
    }

    function createFormatRow(item, meta) {
        const tr = document.createElement('tr');

        const tdLabel = document.createElement('td');
        const labelStrong = document.createElement('strong');
        labelStrong.textContent = item.label;
        tdLabel.appendChild(labelStrong);
        if (item.badge) {
            const tag = document.createElement('span');
            tag.className = 'quality-tag';
            tag.textContent = item.badge;
            tdLabel.appendChild(tag);
        }

        const tdExt = document.createElement('td');
        tdExt.textContent = item.ext || 'MEDIA';

        const tdSize = document.createElement('td');
        tdSize.className = 'size-cell';
        tdSize.textContent = item.size_text || 'Size unavailable';

        const tdAction = document.createElement('td');
        tdAction.className = 'col-action';
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'btn btn-primary btn-sm row-dl-btn';
        btn.textContent = 'Download';
        btn.addEventListener('click', () => {
            clearRowSelection();
            tr.classList.add('row-selected');
            btn.textContent = 'Starting...';
            btn.disabled = true;
            startDownload({
                url: meta.url,
                format_choice: item.id,
                quality_label: `${item.label} (${item.size_text || 'Auto'})`,
                title: meta.title,
                thumbnail: meta.thumbnail,
                platform: meta.platform,
                is_playlist: false,
            }, btn);
        });
        tdAction.appendChild(btn);

        tr.appendChild(tdLabel);
        tr.appendChild(tdExt);
        tr.appendChild(tdSize);
        tr.appendChild(tdAction);
        return tr;
    }

    function renderSinglePreview(meta) {
        currentMeta = meta;
        currentPlaylist = null;
        playlistCard.classList.add('hidden');
        playlistDetectedBar.classList.toggle('hidden', !meta.has_playlist);

        previewThumb.src = meta.thumbnail || '';
        previewThumb.style.display = meta.thumbnail ? 'block' : 'none';
        previewDuration.textContent = meta.duration || 'Auto';
        previewPlatform.textContent = meta.platform || 'Web';
        previewAlgorithm.textContent = meta.algorithm || 'Extractor';
        previewTitle.textContent = meta.title || 'Untitled Video';
        previewUploader.textContent = meta.uploader || 'Unknown';
        previewViews.textContent = meta.view_count
            ? ` · ${Number(meta.view_count).toLocaleString()} views`
            : '';

        const videoList = meta.video_presets || [];
        const audioList = meta.audio_presets || [];
        const rawList = meta.raw_formats || [];

        tabVideoBtn.textContent = `Video (MP4) · ${videoList.length}`;
        tabAudioBtn.textContent = `Audio (MP3 / M4A) · ${audioList.length}`;
        tabRawBtn.textContent = `All Raw Streams · ${rawList.length}`;

        videoPresetsGrid.innerHTML = '';
        videoList.forEach((item) => {
            videoPresetsGrid.appendChild(createFormatRow(item, meta));
        });

        audioPresetsGrid.innerHTML = '';
        audioList.forEach((item) => {
            audioPresetsGrid.appendChild(createFormatRow(item, meta));
        });

        rawFormatsGrid.innerHTML = '';
        if (rawList.length === 0) {
            rawFormatsGrid.innerHTML = '<tr><td colspan="4" class="empty-cell">No separate raw streams reported for this source.</td></tr>';
        } else {
            rawList.forEach((item) => {
                rawFormatsGrid.appendChild(createFormatRow(item, meta));
            });
        }

        previewCard.classList.remove('hidden');
        previewCard.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }

    function renderPlaylistPreview(pl) {
        currentPlaylist = pl;
        currentMeta = null;
        previewCard.classList.add('hidden');

        playlistThumb.src = pl.thumbnail || '';
        playlistThumb.style.display = pl.thumbnail ? 'block' : 'none';
        playlistCountBadge.textContent = `${pl.video_count} Videos`;
        playlistPlatform.textContent = pl.platform || 'YouTube Playlist';
        playlistAlgorithm.textContent = pl.algorithm || 'Playlist Extractor';
        playlistTitle.textContent = pl.title || 'YouTube Playlist';
        playlistUploader.textContent = pl.uploader || 'YouTube';
        playlistSkippedNote.textContent = pl.skipped_count
            ? ` · ${pl.skipped_count} private/unavailable skipped`
            : '';

        playlistQualitySelect.innerHTML = '';
        (pl.playlist_presets || []).forEach((preset) => {
            const opt = document.createElement('option');
            opt.value = preset.id;
            opt.textContent = preset.label;
            playlistQualitySelect.appendChild(opt);
        });

        playlistSelectAll.checked = true;
        playlistEntriesBody.innerHTML = '';
        (pl.entries || []).forEach((entry) => {
            const tr = document.createElement('tr');

            const tdCheck = document.createElement('td');
            tdCheck.className = 'col-check';
            const cb = document.createElement('input');
            cb.type = 'checkbox';
            cb.className = 'pl-entry-check';
            cb.checked = true;
            cb.dataset.url = entry.url;
            cb.dataset.title = entry.title;
            tdCheck.appendChild(cb);

            const tdNum = document.createElement('td');
            tdNum.className = 'col-num';
            tdNum.textContent = entry.index;

            const tdTitle = document.createElement('td');
            tdTitle.textContent = entry.title;

            const tdDur = document.createElement('td');
            tdDur.className = 'col-dur';
            tdDur.textContent = entry.duration || '--';

            tr.appendChild(tdCheck);
            tr.appendChild(tdNum);
            tr.appendChild(tdTitle);
            tr.appendChild(tdDur);
            playlistEntriesBody.appendChild(tr);
        });

        updatePlaylistButtonText();
        playlistCard.classList.remove('hidden');
        playlistCard.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }

    function updatePlaylistButtonText() {
        const selected = playlistEntriesBody.querySelectorAll('.pl-entry-check:checked').length;
        downloadPlaylistBtn.textContent = selected > 0
            ? `Download ${selected} Video${selected === 1 ? '' : 's'} (.zip)`
            : 'Select at least 1 video';
        downloadPlaylistBtn.disabled = selected === 0;
    }

    playlistSelectAll.addEventListener('change', () => {
        const checked = playlistSelectAll.checked;
        playlistEntriesBody.querySelectorAll('.pl-entry-check').forEach((cb) => {
            cb.checked = checked;
        });
        updatePlaylistButtonText();
    });

    playlistEntriesBody.addEventListener('change', (e) => {
        if (e.target.classList.contains('pl-entry-check')) {
            const all = playlistEntriesBody.querySelectorAll('.pl-entry-check').length;
            const checked = playlistEntriesBody.querySelectorAll('.pl-entry-check:checked').length;
            playlistSelectAll.checked = all > 0 && checked === all;
            updatePlaylistButtonText();
        }
    });

    async function analyzeUrlRequest(playlistModeOverride = null) {
        hideError();
        const url = urlInput.value.trim();
        if (!url) {
            showError('Please paste a video or playlist URL first.');
            return;
        }

        const playlistMode = playlistModeOverride || (playlistModeCheckbox.checked ? 'playlist' : 'auto');
        setAnalyzing(true);
        try {
            const resp = await fetch('/api/analyze/', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'X-CSRFToken': getCsrfToken(),
                },
                body: JSON.stringify({
                    url,
                    browser_cookies: browserCookiesSelect.value,
                    playlist_mode: playlistMode,
                }),
            });
            const data = await resp.json();
            if (!resp.ok || !data.ok) {
                throw new Error(data.error || 'Could not extract media information.');
            }
            if (data.data.is_playlist) {
                renderPlaylistPreview(data.data);
                showToast(`Playlist loaded (${data.data.video_count} videos).`);
            } else {
                renderSinglePreview(data.data);
                showToast('Qualities and actual sizes loaded.');
            }
        } catch (err) {
            showError(err.message);
        } finally {
            setAnalyzing(false);
        }
    }

    urlForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        await analyzeUrlRequest();
    });

    loadFullPlaylistBtn.addEventListener('click', async () => {
        playlistModeCheckbox.checked = true;
        syncQuickButtonLabel();
        await analyzeUrlRequest('playlist');
    });

    downloadPlaylistBtn.addEventListener('click', async () => {
        if (!currentPlaylist) return;
        const selectedEntries = [];
        playlistEntriesBody.querySelectorAll('.pl-entry-check:checked').forEach((cb) => {
            selectedEntries.push({
                url: cb.dataset.url,
                title: cb.dataset.title,
            });
        });
        if (selectedEntries.length === 0) {
            showError('Please select at least one video from the playlist.');
            return;
        }

        const chosenOpt = playlistQualitySelect.options[playlistQualitySelect.selectedIndex];
        downloadPlaylistBtn.disabled = true;
        downloadPlaylistBtn.textContent = 'Starting Playlist...';
        try {
            await startDownload({
                url: currentPlaylist.url,
                format_choice: playlistQualitySelect.value || 'best_mp4',
                quality_label: chosenOpt ? chosenOpt.textContent : 'Best Quality (MP4)',
                title: currentPlaylist.title,
                thumbnail: currentPlaylist.thumbnail,
                platform: currentPlaylist.platform || 'YouTube Playlist',
                is_playlist: true,
                selected_entries: selectedEntries,
            }, downloadPlaylistBtn);
        } catch {
            updatePlaylistButtonText();
        }
    });

    quickDownloadBtn.addEventListener('click', async () => {
        hideError();
        const url = urlInput.value.trim();
        if (!url) {
            showError('Please paste a video or playlist URL first.');
            return;
        }
        const looksLikeExplicitPl = /\/playlist\b/i.test(url) && /[?&]list=/i.test(url);
        const isPl = playlistModeCheckbox.checked || looksLikeExplicitPl;

        quickSpinner.classList.remove('hidden');
        quickDownloadBtn.disabled = true;
        try {
            await startDownload({
                url,
                format_choice: 'best_mp4',
                quality_label: isPl ? 'Playlist Best MP4 (.zip)' : 'Best Quality (MP4)',
                title: isPl ? 'Downloading Full Playlist...' : (currentMeta && currentMeta.url === url ? currentMeta.title : 'Fetching & Downloading...'),
                thumbnail: currentMeta && currentMeta.url === url ? currentMeta.thumbnail : '',
                platform: isPl ? 'YouTube Playlist' : (currentMeta && currentMeta.url === url ? currentMeta.platform : 'Web'),
                is_playlist: isPl,
            });
        } finally {
            quickSpinner.classList.add('hidden');
            quickDownloadBtn.disabled = false;
        }
    });

    async function startDownload(payload, sourceBtn = null) {
        hideError();
        if (activePollTimer) {
            clearInterval(activePollTimer);
            activePollTimer = null;
        }

        try {
            const resp = await fetch('/api/download/', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'X-CSRFToken': getCsrfToken(),
                },
                body: JSON.stringify({
                    ...payload,
                    browser_cookies: browserCookiesSelect.value,
                }),
            });
            const data = await resp.json();
            if (!resp.ok || !data.ok) {
                throw new Error(data.error || 'Failed to start download job.');
            }

            if (sourceBtn) {
                sourceBtn.textContent = 'Downloading...';
            }

            updateProgressUI(data.job);
            activeDownloadCard.classList.remove('hidden');
            activeDownloadCard.scrollIntoView({ behavior: 'smooth', block: 'nearest' });

            pollJobStatus(data.job.id, sourceBtn, payload.is_playlist);
        } catch (err) {
            if (sourceBtn) {
                if (sourceBtn === downloadPlaylistBtn) {
                    updatePlaylistButtonText();
                } else {
                    sourceBtn.textContent = 'Download';
                    sourceBtn.disabled = false;
                }
            }
            showError(err.message);
        }
    }

    function updateProgressUI(job) {
        jobAlgoTag.textContent = job.algorithm_used || 'Extraction Pipeline';
        jobTitle.textContent = job.title || 'Downloading Media...';
        jobStageText.textContent = job.stage_message || 'Working...';
        const pct = Math.min(100, Math.max(0, Number(job.progress || 0)));
        jobPercent.textContent = `${pct.toFixed(0)}%`;
        jobProgressBar.style.width = `${pct}%`;

        if (job.human_downloaded && job.human_total) {
            jobDownloaded.textContent = `Downloaded: ${job.human_downloaded} / ${job.human_total}`;
        } else if (job.human_downloaded) {
            jobDownloaded.textContent = `Downloaded: ${job.human_downloaded}`;
        } else if (job.human_file_size) {
            jobDownloaded.textContent = `Size: ${job.human_file_size}`;
        } else {
            jobDownloaded.textContent = 'Downloaded: --';
        }

        jobSpeed.textContent = `Speed: ${job.speed || '--'}`;
        jobEta.textContent = `Progress: ${job.eta || '--'}`;
        jobQualityBadge.textContent = `Quality: ${job.quality_label || 'Best MP4'}`;

        if (job.status === 'completed' && job.file_ready) {
            jobCompleteActions.classList.remove('hidden');
            manualSaveLink.href = job.download_url;
            manualSaveLink.textContent = job.file_name && job.file_name.endsWith('.zip')
                ? 'Save Playlist (.zip) to Laptop'
                : 'Save Video to Laptop';
            savedFileInfo.textContent = `${job.file_name} (${job.human_file_size || ''})`;
        } else {
            jobCompleteActions.classList.add('hidden');
        }
    }

    function triggerBrowserAutoSave(downloadUrl, fileName) {
        const a = document.createElement('a');
        a.href = downloadUrl;
        a.download = fileName || '';
        document.body.appendChild(a);
        a.click();
        a.remove();
    }

    function pollJobStatus(jobId, sourceBtn = null, isPlaylist = false) {
        activePollTimer = setInterval(async () => {
            try {
                const resp = await fetch(`/api/status/${jobId}/`);
                if (!resp.ok) return;
                const data = await resp.json();
                const job = data.job;
                updateProgressUI(job);

                if (job.status === 'completed') {
                    clearInterval(activePollTimer);
                    activePollTimer = null;
                    if (sourceBtn) {
                        if (sourceBtn === downloadPlaylistBtn) {
                            updatePlaylistButtonText();
                        } else {
                            sourceBtn.textContent = 'Completed';
                            sourceBtn.disabled = false;
                        }
                    }
                    showToast(isPlaylist ? 'Playlist ZIP ready! Auto-saving to laptop...' : 'Download ready! Saving...');
                    triggerBrowserAutoSave(job.download_url, job.file_name);
                } else if (job.status === 'failed') {
                    clearInterval(activePollTimer);
                    activePollTimer = null;
                    if (sourceBtn) {
                        if (sourceBtn === downloadPlaylistBtn) {
                            updatePlaylistButtonText();
                        } else {
                            sourceBtn.textContent = 'Download';
                            sourceBtn.disabled = false;
                        }
                    }
                    showError(job.error_message || 'Download failed.');
                }
            } catch {
                // Keep polling transiently
            }
        }, 700);
    }

    // Cookies upload / clear
    uploadCookiesBtn.addEventListener('click', async () => {
        const file = cookiesFileInput.files[0];
        if (!file) {
            showToast('Select a cookies.txt file first.');
            return;
        }
        const formData = new FormData();
        formData.append('cookies_file', file);
        try {
            const resp = await fetch('/api/cookies/upload/', {
                method: 'POST',
                headers: { 'X-CSRFToken': getCsrfToken() },
                body: formData,
            });
            const data = await resp.json();
            if (!resp.ok || !data.ok) throw new Error(data.error || 'Upload failed.');
            cookieStatusText.textContent = 'Custom cookies.txt is active for this session.';
            clearCookiesBtn.classList.remove('hidden');
            showToast('Cookies uploaded.');
        } catch (err) {
            showError(err.message);
        }
    });

    clearCookiesBtn.addEventListener('click', async () => {
        await fetch('/api/cookies/clear/', {
            method: 'POST',
            headers: { 'X-CSRFToken': getCsrfToken() },
        });
        cookiesFileInput.value = '';
        cookieStatusText.textContent = 'Optional Netscape-format cookies.txt file.';
        clearCookiesBtn.classList.add('hidden');
        showToast('Cookies removed.');
    });
})();
