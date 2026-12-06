(() => {
    const urlForm = document.getElementById('urlForm');
    const urlInput = document.getElementById('videoUrlInput');
    const clearUrlBtn = document.getElementById('clearUrlBtn');
    const pasteUrlBtn = document.getElementById('pasteUrlBtn');
    const analyzeBtn = document.getElementById('analyzeBtn');
    const analyzeSpinner = document.getElementById('analyzeSpinner');
    const analyzeBtnText = document.getElementById('analyzeBtnText');
    const quickDownloadBtn = document.getElementById('quickDownloadBtn');
    const quickSpinner = document.getElementById('quickSpinner');
    const browserCookiesSelect = document.getElementById('browserCookiesSelect');
    const cookiesFileInput = document.getElementById('cookiesFileInput');
    const uploadCookiesBtn = document.getElementById('uploadCookiesBtn');
    const clearCookiesBtn = document.getElementById('clearCookiesBtn');
    const cookieStatusText = document.getElementById('cookieStatusText');

    const errorBanner = document.getElementById('errorBanner');
    const errorMessage = document.getElementById('errorMessage');
    const closeErrorBtn = document.getElementById('closeErrorBtn');

    const previewCard = document.getElementById('previewCard');
    const previewThumb = document.getElementById('previewThumb');
    const previewDuration = document.getElementById('previewDuration');
    const previewPlatform = document.getElementById('previewPlatform');
    const previewAlgorithm = document.getElementById('previewAlgorithm');
    const previewTitle = document.getElementById('previewTitle');
    const previewUploader = document.getElementById('previewUploader');
    const previewViews = document.getElementById('previewViews');
    const videoPresetsGrid = document.getElementById('videoPresetsGrid');
    const audioPresetsGrid = document.getElementById('audioPresetsGrid');
    const rawFormatsGrid = document.getElementById('rawFormatsGrid');

    const activeDownloadCard = document.getElementById('activeDownloadCard');
    const jobAlgoTag = document.getElementById('jobAlgoTag');
    const jobTitle = document.getElementById('jobTitle');
    const jobStageText = document.getElementById('jobStageText');
    const jobPercent = document.getElementById('jobPercent');
    const jobProgressBar = document.getElementById('jobProgressBar');
    const jobSpeed = document.getElementById('jobSpeed');
    const jobEta = document.getElementById('jobEta');
    const jobQualityBadge = document.getElementById('jobQualityBadge');
    const jobCompleteActions = document.getElementById('jobCompleteActions');
    const manualSaveLink = document.getElementById('manualSaveLink');
    const savedFileInfo = document.getElementById('savedFileInfo');
    const toastEl = document.getElementById('toast');

    let currentMeta = null;
    let activePollTimer = null;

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

    urlInput.addEventListener('input', () => {
        clearUrlBtn.classList.toggle('hidden', !urlInput.value.trim());
    });

    clearUrlBtn.addEventListener('click', () => {
        urlInput.value = '';
        clearUrlBtn.classList.add('hidden');
        urlInput.focus();
    });

    pasteUrlBtn.addEventListener('click', async () => {
        try {
            const text = await navigator.clipboard.readText();
            if (text) {
                urlInput.value = text.trim();
                clearUrlBtn.classList.remove('hidden');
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
        tdSize.textContent = item.size_text || 'Auto';

        const tdAction = document.createElement('td');
        tdAction.className = 'col-action';
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'btn btn-primary btn-sm';
        btn.textContent = 'Download';
        btn.addEventListener('click', () => {
            startDownload({
                url: meta.url,
                format_choice: item.id,
                quality_label: item.label,
                title: meta.title,
                thumbnail: meta.thumbnail,
                platform: meta.platform,
            });
        });
        tdAction.appendChild(btn);

        tr.appendChild(tdLabel);
        tr.appendChild(tdExt);
        tr.appendChild(tdSize);
        tr.appendChild(tdAction);
        return tr;
    }

    function renderPreview(meta) {
        currentMeta = meta;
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

        videoPresetsGrid.innerHTML = '';
        (meta.video_presets || []).forEach((item) => {
            videoPresetsGrid.appendChild(createFormatRow(item, meta));
        });

        audioPresetsGrid.innerHTML = '';
        (meta.audio_presets || []).forEach((item) => {
            audioPresetsGrid.appendChild(createFormatRow(item, meta));
        });

        rawFormatsGrid.innerHTML = '';
        const rawList = meta.raw_formats || [];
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

    urlForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        hideError();
        const url = urlInput.value.trim();
        if (!url) {
            showError('Please paste a video URL first.');
            return;
        }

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
                }),
            });
            const data = await resp.json();
            if (!resp.ok || !data.ok) {
                throw new Error(data.error || 'Could not extract video formats.');
            }
            renderPreview(data.data);
            showToast('Formats loaded.');
        } catch (err) {
            showError(err.message);
        } finally {
            setAnalyzing(false);
        }
    });

    quickDownloadBtn.addEventListener('click', async () => {
        hideError();
        const url = urlInput.value.trim();
        if (!url) {
            showError('Please paste a video URL first.');
            return;
        }
        quickSpinner.classList.remove('hidden');
        quickDownloadBtn.disabled = true;
        try {
            await startDownload({
                url,
                format_choice: 'best_mp4',
                quality_label: 'Best Quality (MP4)',
                title: currentMeta && currentMeta.url === url ? currentMeta.title : 'Fetching & Downloading...',
                thumbnail: currentMeta && currentMeta.url === url ? currentMeta.thumbnail : '',
                platform: currentMeta && currentMeta.url === url ? currentMeta.platform : 'Web',
            });
        } finally {
            quickSpinner.classList.add('hidden');
            quickDownloadBtn.disabled = false;
        }
    });

    async function startDownload(payload) {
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

            updateProgressUI(data.job);
            activeDownloadCard.classList.remove('hidden');
            activeDownloadCard.scrollIntoView({ behavior: 'smooth', block: 'nearest' });

            pollJobStatus(data.job.id);
        } catch (err) {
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
        jobSpeed.textContent = `Speed: ${job.speed || '--'}`;
        jobEta.textContent = `ETA: ${job.eta || '--'}`;
        jobQualityBadge.textContent = `Quality: ${job.quality_label || 'Best MP4'}`;

        if (job.status === 'completed' && job.file_ready) {
            jobCompleteActions.classList.remove('hidden');
            manualSaveLink.href = job.download_url;
            savedFileInfo.textContent = `${job.file_name} (${job.human_file_size || ''})`;
        } else {
            jobCompleteActions.classList.add('hidden');
        }
    }

    function pollJobStatus(jobId) {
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
                    showToast('Download ready.');
                    const a = document.createElement('a');
                    a.href = job.download_url;
                    a.download = job.file_name || '';
                    document.body.appendChild(a);
                    a.click();
                    a.remove();
                } else if (job.status === 'failed') {
                    clearInterval(activePollTimer);
                    activePollTimer = null;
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
