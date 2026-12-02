// Voice-Match Finder frontend
// Vanilla JS, no build step. Talks to the FastAPI backend defined in app/main.py.

(() => {
  'use strict';

  // ---------------------------------------------------------------------
  // Small shared state
  // ---------------------------------------------------------------------
  const state = {
    songs: [],           // from /api/songs
    songCache: new Map(), // `${sha1}:${mode}` -> full feature JSON
    summary: null,       // from /api/summary
    summaryStale: true,  // true when the aggregate needs refetching (e.g. after a mode change)
    progressTimer: null,
    currentSongSha1: null, // sha1 of the song currently shown on the Detail tab
    currentSongMode: null, // mode currently shown on the Detail tab
    downloadTimer: null,
  };

  // ---------------------------------------------------------------------
  // Utilities
  // ---------------------------------------------------------------------
  function $(sel, root = document) {
    return root.querySelector(sel);
  }
  function $all(sel, root = document) {
    return Array.from(root.querySelectorAll(sel));
  }

  async function fetchJSON(url, options) {
    const res = await fetch(url, options);
    if (!res.ok) {
      const err = new Error(`${url} -> ${res.status}`);
      err.status = res.status;
      try {
        err.body = await res.json();
      } catch (_) {
        /* ignore */
      }
      throw err;
    }
    return res.json();
  }

  function shortenFilename(name, maxLen = 22) {
    if (!name) return '';
    const base = name.replace(/\.[^/.]+$/, '');
    if (base.length <= maxLen) return base;
    return base.slice(0, maxLen - 1) + '…';
  }

  function formatMMSS(totalSeconds) {
    if (totalSeconds == null || Number.isNaN(totalSeconds)) return '--:--';
    const m = Math.floor(totalSeconds / 60);
    const s = Math.floor(totalSeconds % 60);
    return `${m}:${String(s).padStart(2, '0')}`;
  }

  function fmt(value, digits = 1, suffix = '') {
    if (value === null || value === undefined || Number.isNaN(value)) return '–';
    return `${Number(value).toFixed(digits)}${suffix}`;
  }

  async function copyToClipboard(text) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch (_) {
      // Fallback for non-secure contexts.
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      let ok = false;
      try {
        ok = document.execCommand('copy');
      } catch (_) {
        ok = false;
      }
      document.body.removeChild(ta);
      return ok;
    }
  }

  // ---------------------------------------------------------------------
  // Tabs
  // ---------------------------------------------------------------------
  function initTabs() {
    $all('.tab-btn').forEach((btn) => {
      btn.addEventListener('click', () => switchTab(btn.dataset.tab));
    });
    $all('[data-goto]').forEach((btn) => {
      btn.addEventListener('click', () => switchTab(btn.dataset.goto));
    });
  }

  function switchTab(tabName) {
    $all('.tab-btn').forEach((btn) => {
      btn.classList.toggle('active', btn.dataset.tab === tabName);
    });
    $all('.tab-panel').forEach((panel) => {
      panel.classList.toggle('active', panel.id === `tab-${tabName}`);
    });

    // A song's chosen mode may have changed on the Detail tab since the Overview
    // was last rendered; refetch so badges/notes/charts reflect the latest aggregate.
    if (tabName === 'overview' && state.summaryStale) {
      loadOverview();
    }
    // The Analyze table's segmented control may be stale if the mode changed
    // elsewhere (e.g. Detail tab) while this tab wasn't visible.
    if (tabName === 'analyze' && state.songs.length) {
      renderSongsTable(state.songs);
    }
  }

  function getActiveTab() {
    const active = $('.tab-btn.active');
    return active ? active.dataset.tab : 'overview';
  }

  // ---------------------------------------------------------------------
  // Tab 3: Analyze / status
  // ---------------------------------------------------------------------
  async function loadSongsList() {
    try {
      const songs = await fetchJSON('/api/songs');
      state.songs = songs;
      renderSongsTable(songs);
      return songs;
    } catch (e) {
      console.error('Failed to load songs', e);
      const tbody = $('#songs-list-body');
      if (tbody) {
        tbody.innerHTML = `<tr><td colspan="4" class="error-text">Failed to load songs: ${e.message}</td></tr>`;
      }
      return [];
    }
  }

  function renderSongsTable(songs) {
    const tbody = $('#songs-list-body');
    if (!tbody) return;
    if (!songs.length) {
      tbody.innerHTML = '<tr><td colspan="4">No song files found in the reference folder.</td></tr>';
      return;
    }
    tbody.innerHTML = songs.map((s) => `
      <tr data-sha1="${escapeHTML(s.sha1)}">
        <td>${escapeHTML(s.filename)}</td>
        <td>${badge(s.analyzed_vocals, 'Analyzed', 'Not analyzed')}</td>
        <td>${badge(s.analyzed_full, 'Analyzed', 'Not analyzed')}</td>
        <td>${modeToggleCellHTML(s.sha1, s.chosen_mode)}</td>
      </tr>
    `).join('');

    $all('.mode-toggle-cell', tbody).forEach((toggle) => {
      $all('.mode-btn', toggle).forEach((btn) => {
        btn.addEventListener('click', async () => {
          const sha1 = toggle.dataset.sha1;
          const mode = btn.dataset.mode;
          if (mode === toggle.dataset.mode) return;
          await persistSongMode(sha1, mode);
          renderSongsTable(state.songs);
          await mirrorModeChangeToDetail(sha1, mode);
        });
      });
    });
  }

  function modeToggleCellHTML(sha1, chosenMode) {
    return `
      <div class="mode-toggle mode-toggle-cell" data-sha1="${escapeHTML(sha1)}" data-mode="${escapeHTML(chosenMode)}" role="group" aria-label="Chosen mode">
        <button class="mode-btn${chosenMode !== 'full' ? ' active' : ''}" data-mode="vocals">Isolated vocals</button>
        <button class="mode-btn${chosenMode === 'full' ? ' active' : ''}" data-mode="full">Whole song</button>
      </div>
    `;
  }

  function badge(isTrue, trueLabel, falseLabel) {
    if (isTrue) {
      return `<span class="badge badge-ok">&#10003; ${trueLabel}</span>`;
    }
    return `<span class="badge badge-muted">${falseLabel}</span>`;
  }

  function escapeHTML(str) {
    if (str == null) return '';
    return String(str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function initAnalyzeTab() {
    const btn = $('#analyze-all-btn');
    if (!btn) return;
    btn.addEventListener('click', async () => {
      btn.disabled = true;
      try {
        const res = await fetchJSON('/api/analyze', { method: 'POST' });
        if (res.started) {
          $('#progress-wrap').hidden = false;
          $('#progress-error').hidden = true;
          startProgressPolling();
        } else {
          alert(res.reason || 'Could not start analysis (already running?)');
          btn.disabled = false;
          // Might already be running from another trigger; poll anyway.
          startProgressPolling();
        }
      } catch (e) {
        alert(`Failed to start analysis: ${e.message}`);
        btn.disabled = false;
      }
    });
  }

  function startProgressPolling() {
    if (state.progressTimer) return; // already polling
    const poll = async () => {
      try {
        const progress = await fetchJSON('/api/progress');
        renderProgress(progress);
        if (progress.running) {
          state.progressTimer = setTimeout(poll, 2000);
        } else {
          state.progressTimer = null;
          $('#analyze-all-btn').disabled = false;
          // Batch finished (or was never running): refresh everything.
          state.summaryStale = true;
          await loadSongsList();
          if (getActiveTab() === 'overview') {
            await loadOverview();
          }
        }
      } catch (e) {
        console.error('Progress poll failed', e);
        state.progressTimer = null;
        $('#analyze-all-btn').disabled = false;
      }
    };
    poll();
  }

  function renderProgress(progress) {
    const wrap = $('#progress-wrap');
    const fill = $('#progress-bar-fill');
    const text = $('#progress-text');
    const errEl = $('#progress-error');
    wrap.hidden = false;

    const total = progress.total || 0;
    const done = progress.done || 0;
    const pct = total > 0 ? Math.round((done / total) * 100) : 0;
    fill.style.width = `${pct}%`;

    if (progress.running) {
      const current = progress.current ? escapeHTML(progress.current) : '–';
      text.textContent = `Analyzing: ${current} (${done} of ${total})`;
    } else if (total > 0) {
      text.textContent = `Done: ${done} of ${total} analyzed.`;
    } else {
      text.textContent = 'Idle.';
    }

    if (progress.error) {
      errEl.hidden = false;
      errEl.textContent = `Error: ${progress.error}`;
    } else {
      errEl.hidden = true;
    }
  }

  // ---------------------------------------------------------------------
  // Tab 1: Overview ("The Thing")
  // ---------------------------------------------------------------------
  let pitchRangeChart = null;

  async function loadOverview() {
    const emptyEl = $('#overview-empty');
    const loadingEl = $('#overview-loading');
    const contentEl = $('#overview-content');

    loadingEl.hidden = false;
    emptyEl.hidden = true;
    contentEl.hidden = true;

    let summary;
    try {
      summary = await fetchJSON('/api/summary');
    } catch (e) {
      loadingEl.hidden = true;
      emptyEl.hidden = false;
      emptyEl.textContent = `Failed to load summary: ${e.message}`;
      return;
    }
    state.summary = summary;
    state.summaryStale = false;

    const songCount = summary?.aggregate?.song_count || 0;
    if (!songCount) {
      loadingEl.hidden = true;
      emptyEl.hidden = false;
      return;
    }

    // Songs list drives the whole-song note + per-chart badges; keep it fresh.
    const songs = await loadSongsList();

    renderWholeSongNote(songs);
    renderHeadlineAndBullets(summary.summary);
    renderSearchTerms(summary.summary);
    renderOutlier(summary.summary);
    renderHeatmap(summary.aggregate.timbre, songs);

    loadingEl.hidden = true;
    contentEl.hidden = false;

    // Pitch range chart needs per-song detail; fetch after the quick stuff renders.
    await renderPitchRangeChart(songs);
  }

  function wholeSongMap(songs) {
    const map = new Map();
    (songs || []).forEach((s) => map.set(s.filename, s.chosen_mode === 'full'));
    return map;
  }

  function renderWholeSongNote(songs) {
    const note = $('#whole-song-note');
    if (!note) return;
    const wholeSongCount = (songs || []).filter((s) => s.chosen_mode === 'full').length;
    if (!wholeSongCount) {
      note.hidden = true;
      return;
    }
    note.hidden = false;
    note.textContent = `${wholeSongCount} of ${songs.length} songs set to whole-song (their production is part of the match).`;
  }

  function renderHeadlineAndBullets(summary) {
    $('#headline').textContent = summary?.headline || '';
    const bulletsEl = $('#bullets');
    const bullets = summary?.bullets || [];
    bulletsEl.innerHTML = bullets.map((b) => `<li>${escapeHTML(b)}</li>`).join('');
  }

  function renderSearchTerms(summary) {
    const wrap = $('#search-terms');
    const terms = summary?.search_terms || [];
    if (!terms.length) {
      wrap.innerHTML = '<span class="hint">No search terms available.</span>';
      return;
    }
    wrap.innerHTML = terms.map((t, i) =>
      `<button class="chip" data-term="${escapeHTML(t)}" data-idx="${i}">${escapeHTML(t)}</button>`
    ).join('');
    $all('.chip', wrap).forEach((chip) => {
      chip.addEventListener('click', async () => {
        const ok = await copyToClipboard(chip.dataset.term);
        const original = chip.textContent;
        chip.classList.add('chip-copied');
        chip.textContent = ok ? 'Copied!' : 'Copy failed';
        setTimeout(() => {
          chip.classList.remove('chip-copied');
          chip.textContent = original;
        }, 1200);
      });
    });
  }

  function renderOutlier(summary) {
    const card = $('#outlier-card');
    const note = summary?.outlier_note;
    if (!note) {
      card.hidden = true;
      return;
    }
    card.hidden = false;
    $('#outlier-note').textContent = note;
  }

  function renderHeatmap(timbre, songs) {
    const wrap = $('#heatmap-wrap');
    if (!timbre || !timbre.labels || !timbre.labels.length) {
      wrap.innerHTML = '<p class="hint">No timbre data available.</p>';
      return;
    }
    const labels = timbre.labels;
    const matrix = timbre.matrix || [];
    const isWholeSong = wholeSongMap(songs);
    const displayLabels = labels.map((l) => shortenFilename(l) + (isWholeSong.get(l) ? ' (whole song)' : ''));

    let html = '<table class="heatmap-table"><thead><tr><th></th>';
    displayLabels.forEach((l, i) => {
      html += `<th title="${escapeHTML(labels[i])}"><span class="rot">${escapeHTML(l)}</span></th>`;
    });
    html += '</tr></thead><tbody>';

    matrix.forEach((row, i) => {
      html += `<tr><th title="${escapeHTML(labels[i])}">${escapeHTML(displayLabels[i])}</th>`;
      row.forEach((val) => {
        const color = heatColor(val);
        html += `<td style="background:${color}" title="${val.toFixed(3)}">${val.toFixed(2)}</td>`;
      });
      html += '</tr>';
    });
    html += '</tbody></table>';
    wrap.innerHTML = html;
  }

  // Map a similarity value (roughly -1..1, typically 0..1) to a red->green color.
  function heatColor(value) {
    const clamped = Math.max(0, Math.min(1, value));
    // Hue 0 (red) -> 120 (green)
    const hue = clamped * 120;
    return `hsl(${hue}, 70%, 45%)`;
  }

  async function getSongDetail(sha1, mode) {
    const cacheKey = `${sha1}:${mode}`;
    if (state.songCache.has(cacheKey)) return state.songCache.get(cacheKey);
    const data = await fetchJSON(`/api/songs/${sha1}?mode=${mode}`);
    state.songCache.set(cacheKey, data);
    return data;
  }

  // A song counts as "analyzed" for chart/list purposes if it has data in its chosen mode.
  function isSongAnalyzed(s) {
    return s.chosen_mode === 'full' ? s.analyzed_full : s.analyzed_vocals;
  }

  async function renderPitchRangeChart(songsArg) {
    const canvas = $('#pitch-range-chart');
    if (!canvas) return;

    const songs = songsArg || (state.songs.length ? state.songs : await loadSongsList());
    const analyzedSongs = songs.filter(isSongAnalyzed);

    if (!analyzedSongs.length) {
      const wrap = canvas.closest('.chart-wrap');
      if (wrap) wrap.innerHTML = '<p class="hint">No analyzed songs yet.</p>';
      return;
    }

    const details = [];
    for (const s of analyzedSongs) {
      try {
        const d = await getSongDetail(s.sha1, s.chosen_mode);
        details.push({ ...d, _wholeSong: s.chosen_mode === 'full' });
      } catch (e) {
        console.warn(`Could not load detail for ${s.filename}`, e);
      }
    }

    const labels = details.map((d) => shortenFilename(d.filename) + (d._wholeSong ? ' (whole song)' : ''));
    const rangeData = details.map((d) => [d.pitch.tessitura_low_hz, d.pitch.tessitura_high_hz]);

    // Scatter overlay: one point per sustained note, y = song index, x = median_hz.
    const scatterPoints = [];
    details.forEach((d, idx) => {
      (d.sustained_notes || []).forEach((note) => {
        scatterPoints.push({ x: note.median_hz, y: idx, note: note.note });
      });
    });

    if (pitchRangeChart) {
      pitchRangeChart.destroy();
      pitchRangeChart = null;
    }

    pitchRangeChart = new Chart(canvas.getContext('2d'), {
      data: {
        labels,
        datasets: [
          {
            type: 'bar',
            label: 'Tessitura range',
            data: rangeData,
            backgroundColor: 'rgba(90, 160, 255, 0.45)',
            borderColor: 'rgba(90, 160, 255, 0.9)',
            borderWidth: 1,
            borderSkipped: false,
            barPercentage: 0.5,
          },
          {
            type: 'scatter',
            label: 'Sustained notes',
            data: scatterPoints,
            backgroundColor: 'rgba(255, 140, 60, 0.9)',
            pointRadius: 4,
            pointHoverRadius: 6,
          },
        ],
      },
      options: {
        indexAxis: 'y',
        responsive: true,
        maintainAspectRatio: false,
        scales: {
          x: {
            type: 'linear',
            title: { display: true, text: 'Frequency (Hz)' },
          },
          y: {
            type: 'linear',
            min: -0.5,
            max: labels.length - 0.5,
            ticks: {
              stepSize: 1,
              callback: (value) => labels[value] ?? '',
            },
            title: { display: true, text: 'Song' },
          },
        },
        plugins: {
          legend: { display: true },
          tooltip: {
            callbacks: {
              label: (ctx) => {
                if (ctx.dataset.type === 'scatter') {
                  const p = ctx.raw;
                  return `Sustained note ${p.note}: ${p.x.toFixed(1)} Hz`;
                }
                const [lo, hi] = ctx.raw;
                return `Tessitura: ${lo.toFixed(1)}–${hi.toFixed(1)} Hz`;
              },
            },
          },
        },
      },
    });
  }

  // ---------------------------------------------------------------------
  // Tab 2: Per-song detail
  // ---------------------------------------------------------------------
  let pitchHistogramChart = null;

  async function initDetailTab() {
    const emptyEl = $('#detail-empty');
    const contentEl = $('#detail-content');
    const songs = state.songs.length ? state.songs : await loadSongsList();
    const analyzedSongs = songs.filter(isSongAnalyzed);

    if (!analyzedSongs.length) {
      emptyEl.hidden = false;
      contentEl.hidden = true;
      return;
    }

    emptyEl.hidden = true;
    contentEl.hidden = false;

    const select = $('#song-select');
    select.innerHTML = analyzedSongs.map((s) =>
      `<option value="${escapeHTML(s.sha1)}">${escapeHTML(s.filename)}</option>`
    ).join('');

    select.onchange = () => showSongDetail(select.value);
    // Show the first song by default.
    await showSongDetail(analyzedSongs[0].sha1);
  }

  function findSongBySha1(sha1) {
    return state.songs.find((s) => s.sha1 === sha1);
  }

  function initSongModeToggle() {
    const toggle = $('#song-mode-toggle');
    if (!toggle) return;
    $all('.mode-btn', toggle).forEach((btn) => {
      btn.addEventListener('click', async () => {
        const mode = btn.dataset.mode;
        if (mode === state.currentSongMode) return;
        await switchSongMode(mode);
      });
    });
  }

  function setSongModeToggleUI(mode) {
    const toggle = $('#song-mode-toggle');
    if (!toggle) return;
    $all('.mode-btn', toggle).forEach((btn) => {
      btn.classList.toggle('active', btn.dataset.mode === mode);
    });
  }

  // Persist a song's chosen analysis mode to the backend and keep local state
  // (state.songs, summary staleness) in sync. Shared by both the Detail page
  // toggle and the Analyze tab's per-row segmented control.
  async function persistSongMode(sha1, mode) {
    try {
      const updated = await fetchJSON(`/api/songs/${sha1}/mode`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ mode }),
      });
      // Keep the local song list in sync so Overview badges / Analyze table are right.
      const song = findSongBySha1(sha1);
      if (song) song.chosen_mode = updated.chosen_mode;
      // The aggregate now reflects a different mode for this song; refetch next time
      // the Overview is shown.
      state.summaryStale = true;
      return updated;
    } catch (e) {
      console.error('Failed to persist mode change', e);
      alert(`Failed to save mode choice: ${e.message}`);
      return null;
    }
  }

  // If the song whose mode just changed is the one currently open on the Detail
  // tab, update its toggle UI and re-fetch/re-render so everything (including the
  // pitch timeline) reflects the new mode too.
  async function mirrorModeChangeToDetail(sha1, mode) {
    if (sha1 !== state.currentSongSha1) return;
    if (mode === state.currentSongMode) return;
    await showSongDetail(sha1, mode);
  }

  async function switchSongMode(mode) {
    const sha1 = state.currentSongSha1;
    if (!sha1) return;

    // Re-fetch and re-render in the new mode.
    await showSongDetail(sha1, mode);

    // Persist the choice; this is what feeds the cross-song aggregate.
    await persistSongMode(sha1, mode);

    // The Analyze tab reads from state.songs already; re-render its table so the
    // segmented control there reflects this change too.
    if ($('#songs-list-body')) renderSongsTable(state.songs);
  }

  async function showSongDetail(sha1, mode) {
    const body = $('#song-detail-body');
    body.hidden = true;

    const song = findSongBySha1(sha1);
    const effectiveMode = mode || song?.chosen_mode || 'vocals';

    let data;
    try {
      data = await getSongDetail(sha1, effectiveMode);
    } catch (e) {
      alert(`Failed to load song detail: ${e.message}`);
      return;
    }

    state.currentSongSha1 = sha1;
    state.currentSongMode = effectiveMode;
    setSongModeToggleUI(effectiveMode);

    $('#song-filename').textContent = data.filename;

    const audio = $('#song-audio');
    audio.src = data.audio_url;

    renderSongStats(data);
    renderPitchHistogram(data);
    renderSustainedNotesTable(data, audio);

    body.hidden = false;
    // Init the timeline AFTER the body is visible so the canvas has real layout
    // dimensions to size its drawing buffer against (else it draws at 1x1).
    initPitchTimeline(data, audio);
  }

  // ---------------------------------------------------------------------
  // Live pitch timeline (Detail tab)
  // ---------------------------------------------------------------------
  const timeline = {
    rafId: null,
    data: null,      // current song detail JSON (has pitch_track, sustained_notes, duration_sec)
    audio: null,      // the <audio> element being tracked
    resizeHandler: null,
  };

  function hzToNote(hz) {
    if (!hz || !Number.isFinite(hz) || hz <= 0) return null;
    const midi = Math.round(69 + 12 * Math.log2(hz / 440));
    const names = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
    const name = names[((midi % 12) + 12) % 12] + (Math.floor(midi / 12) - 1);
    return { name, midi };
  }

  function initPitchTimeline(data, audio) {
    // Tear down any previous rAF loop / listeners before wiring up the new song.
    stopTimelineLoop();
    if (timeline.resizeHandler) {
      window.removeEventListener('resize', timeline.resizeHandler);
      timeline.resizeHandler = null;
    }
    if (timeline._playHandler) audio.removeEventListener('play', timeline._playHandler);
    if (timeline._pauseHandler) audio.removeEventListener('pause', timeline._pauseHandler);
    if (timeline._endedHandler) audio.removeEventListener('ended', timeline._endedHandler);
    if (timeline._clickHandler) {
      const oldCanvas = $('#pitch-timeline-canvas');
      if (oldCanvas) oldCanvas.removeEventListener('click', timeline._clickHandler);
    }

    const wrap = $('#pitch-timeline-wrap');
    const emptyNote = $('#pitch-timeline-empty');
    const pitchTrack = data.pitch_track;
    const f0 = pitchTrack?.f0_hz;

    if (!pitchTrack || !f0 || !f0.length) {
      if (wrap) wrap.hidden = true;
      if (emptyNote) emptyNote.hidden = false;
      timeline.data = null;
      timeline.audio = null;
      return;
    }

    if (wrap) wrap.hidden = false;
    if (emptyNote) emptyNote.hidden = true;

    timeline.data = data;
    timeline.audio = audio;

    const canvas = $('#pitch-timeline-canvas');
    if (!canvas) return;

    drawTimeline();

    timeline.resizeHandler = () => drawTimeline();
    window.addEventListener('resize', timeline.resizeHandler);

    timeline._clickHandler = (evt) => {
      const rect = canvas.getBoundingClientRect();
      const x = evt.clientX - rect.left;
      const duration = timeline.data.duration_sec || (f0.length * pitchTrack.hop_sec);
      const t = Math.max(0, Math.min(duration, (x / rect.width) * duration));
      audio.currentTime = t;
      if (audio.paused) audio.play();
    };
    canvas.addEventListener('click', timeline._clickHandler);

    timeline._playHandler = () => startTimelineLoop();
    timeline._pauseHandler = () => stopTimelineLoop();
    timeline._endedHandler = () => stopTimelineLoop();
    audio.addEventListener('play', timeline._playHandler);
    audio.addEventListener('pause', timeline._pauseHandler);
    audio.addEventListener('ended', timeline._endedHandler);

    // Draw the playhead/readout at the current position even while paused.
    updatePlayheadAndReadout();
  }

  function startTimelineLoop() {
    if (timeline.rafId != null) return; // already running
    const step = () => {
      updatePlayheadAndReadout();
      timeline.rafId = requestAnimationFrame(step);
    };
    timeline.rafId = requestAnimationFrame(step);
  }

  function stopTimelineLoop() {
    if (timeline.rafId != null) {
      cancelAnimationFrame(timeline.rafId);
      timeline.rafId = null;
    }
  }

  // Compute the y-axis (log2 Hz) bounds for the current song, padded ~1 semitone.
  function timelinePitchBounds(f0) {
    let minHz = Infinity;
    let maxHz = -Infinity;
    for (const hz of f0) {
      if (hz == null || !Number.isFinite(hz) || hz <= 0) continue;
      if (hz < minHz) minHz = hz;
      if (hz > maxHz) maxHz = hz;
    }
    if (!Number.isFinite(minHz) || !Number.isFinite(maxHz)) {
      minHz = 100;
      maxHz = 400;
    }
    const semitone = Math.pow(2, 1 / 12);
    const logMin = Math.log2(minHz / semitone);
    const logMax = Math.log2(maxHz * semitone);
    return { logMin, logMax };
  }

  function drawTimeline() {
    const canvas = $('#pitch-timeline-canvas');
    if (!canvas || !timeline.data) return;
    const pitchTrack = timeline.data.pitch_track;
    const f0 = pitchTrack.f0_hz;
    const hopSec = pitchTrack.hop_sec;
    const duration = timeline.data.duration_sec || (f0.length * hopSec);

    // Size the canvas to its container (handle window resize / retina simply).
    const rect = canvas.getBoundingClientRect();
    const dpr = window.devicePixelRatio || 1;
    const w = Math.max(1, Math.round(rect.width));
    const h = Math.max(1, Math.round(rect.height));
    canvas.width = w * dpr;
    canvas.height = h * dpr;
    const ctx = canvas.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);

    const { logMin, logMax } = timelinePitchBounds(f0);
    const logRange = logMax - logMin || 1;

    const xForTime = (t) => (t / duration) * w;
    const yForHz = (hz) => h - ((Math.log2(hz) - logMin) / logRange) * h;

    const styles = getComputedStyle(document.documentElement);
    const accent = styles.getPropertyValue('--accent').trim() || '#5aa0ff';
    const accentSoft = styles.getPropertyValue('--accent-soft').trim() || 'rgba(90,160,255,0.15)';
    const border = styles.getPropertyValue('--border').trim() || '#2e3242';
    const textMuted = styles.getPropertyValue('--text-muted').trim() || '#9aa0b4';

    // Shade sustained-note spans first, so gridlines/contour draw on top.
    ctx.fillStyle = accentSoft;
    (timeline.data.sustained_notes || []).forEach((note) => {
      const x0 = xForTime(note.start_sec);
      const x1 = xForTime(note.start_sec + note.duration_sec);
      ctx.fillRect(x0, 0, Math.max(1, x1 - x0), h);
    });

    // Octave-C gridlines + labels.
    ctx.strokeStyle = border;
    ctx.fillStyle = textMuted;
    ctx.font = '11px system-ui, sans-serif';
    ctx.lineWidth = 1;
    for (let octave = 0; octave <= 8; octave++) {
      const hz = 440 * Math.pow(2, (octave * 12 - 57) / 12); // C{octave} relative to A4=440
      const logHz = Math.log2(hz);
      if (logHz < logMin || logHz > logMax) continue;
      const y = yForHz(hz);
      ctx.beginPath();
      ctx.moveTo(0, y);
      ctx.lineTo(w, y);
      ctx.stroke();
      ctx.fillText(`C${octave}`, 4, y - 3);
    }

    // Pitch contour: break the polyline at unvoiced (null) frames.
    ctx.strokeStyle = accent;
    ctx.lineWidth = 2;
    ctx.beginPath();
    let drawing = false;
    for (let i = 0; i < f0.length; i++) {
      const hz = f0[i];
      const t = i * hopSec;
      if (hz == null || !Number.isFinite(hz) || hz <= 0) {
        drawing = false;
        continue;
      }
      const x = xForTime(t);
      const y = yForHz(hz);
      if (!drawing) {
        ctx.moveTo(x, y);
        drawing = true;
      } else {
        ctx.lineTo(x, y);
      }
    }
    ctx.stroke();

    // Playhead (drawn separately so it can be refreshed without a full redraw,
    // but a plain draw here keeps things simple when paused / just loaded).
    drawPlayhead(ctx, w, h);
  }

  function drawPlayhead(ctx, w, h) {
    if (!timeline.audio || !timeline.data) return;
    const duration = timeline.data.duration_sec || 1;
    const t = timeline.audio.currentTime || 0;
    const x = (t / duration) * w;
    const styles = getComputedStyle(document.documentElement);
    const error = styles.getPropertyValue('--error').trim() || '#ff6b6b';
    ctx.strokeStyle = error;
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.moveTo(x, 0);
    ctx.lineTo(x, h);
    ctx.stroke();
  }

  function updatePlayheadAndReadout() {
    const canvas = $('#pitch-timeline-canvas');
    if (!canvas || !timeline.data || !timeline.audio) return;

    // Redraw the static contour + fresh playhead. (Simple approach: full redraw
    // each frame; timelines are short/cheap enough for canvas 2D at this scale.)
    drawTimeline();

    const pitchTrack = timeline.data.pitch_track;
    const f0 = pitchTrack.f0_hz;
    const hopSec = pitchTrack.hop_sec;
    const idx = Math.floor(timeline.audio.currentTime / hopSec);
    const hz = (idx >= 0 && idx < f0.length) ? f0[idx] : null;

    const nameEl = $('#live-note-name');
    const hzEl = $('#live-note-hz');
    if (!nameEl || !hzEl) return;

    if (hz == null || !Number.isFinite(hz) || hz <= 0) {
      nameEl.textContent = '–';
      hzEl.textContent = '';
      return;
    }
    const note = hzToNote(hz);
    nameEl.textContent = note ? note.name : '–';
    hzEl.textContent = `${hz.toFixed(1)} Hz`;
  }

  function renderSongStats(data) {
    const grid = $('#song-stats');
    const pitch = data.pitch || {};
    const vibrato = data.vibrato || {};
    const breathiness = data.breathiness || {};

    const hnr = breathiness.mean_hnr_db;
    const breathinessStr = (hnr !== null && hnr !== undefined)
      ? `${fmt(hnr, 1)} dB HNR`
      : (breathiness.noisiness !== null && breathiness.noisiness !== undefined
        ? `${fmt(breathiness.noisiness * 100, 0)}% noisiness (fallback)`
        : '–');

    const vibratoStr = vibrato.fraction_with_vibrato !== undefined
      ? `${fmt((vibrato.fraction_with_vibrato || 0) * 100, 0)}% of notes, ~${fmt(vibrato.mean_rate_hz, 1)} Hz / ${fmt(vibrato.mean_extent_cents, 0)} cents`
      : '–';

    const stats = [
      ['Duration', data.duration_sec != null ? `${fmt(data.duration_sec, 0)} s` : '–'],
      ['Voiced fraction', data.voiced_fraction != null ? `${fmt(data.voiced_fraction * 100, 0)}%` : '–'],
      ['Median note', `${pitch.median_note ?? '–'} (${fmt(pitch.median_hz, 1)} Hz)`],
      ['Tessitura', `${pitch.tessitura_low_note ?? '–'} – ${pitch.tessitura_high_note ?? '–'} (${fmt(pitch.tessitura_low_hz, 0)}–${fmt(pitch.tessitura_high_hz, 0)} Hz)`],
      ['Range', `${fmt(pitch.min_hz, 0)}–${fmt(pitch.max_hz, 0)} Hz`],
      ['Breathiness', breathinessStr],
      ['Vibrato', vibratoStr],
    ];

    grid.innerHTML = stats.map(([label, value]) => `
      <div class="stat-item">
        <div class="stat-label">${escapeHTML(label)}</div>
        <div class="stat-value">${value}</div>
      </div>
    `).join('');
  }

  function renderPitchHistogram(data) {
    const canvas = $('#pitch-histogram-chart');
    if (!canvas) return;
    const histogram = data.pitch?.histogram || [];

    if (pitchHistogramChart) {
      pitchHistogramChart.destroy();
      pitchHistogramChart = null;
    }

    pitchHistogramChart = new Chart(canvas.getContext('2d'), {
      type: 'bar',
      data: {
        labels: histogram.map((h) => h.note),
        datasets: [{
          label: 'Frames',
          data: histogram.map((h) => h.count),
          backgroundColor: 'rgba(90, 160, 255, 0.6)',
          borderColor: 'rgba(90, 160, 255, 0.9)',
          borderWidth: 1,
        }],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        scales: {
          x: { title: { display: true, text: 'Note (low → high)' } },
          y: { title: { display: true, text: 'Count' }, beginAtZero: true },
        },
        plugins: { legend: { display: false } },
      },
    });
  }

  function renderSustainedNotesTable(data, audio) {
    const tbody = $('#sustained-notes-body');
    const notes = data.sustained_notes || [];
    if (!notes.length) {
      tbody.innerHTML = '<tr><td colspan="5">No sustained notes detected.</td></tr>';
      return;
    }
    tbody.innerHTML = notes.map((n, i) => `
      <tr class="clickable-row" data-idx="${i}" tabindex="0" title="Click to play this note">
        <td>${escapeHTML(n.note)}</td>
        <td>${fmt(n.duration_sec, 2)}</td>
        <td>${formatMMSS(n.start_sec)}</td>
        <td>${n.has_vibrato ? fmt(n.vibrato_rate_hz, 2) : '–'}</td>
        <td>${n.has_vibrato ? fmt(n.vibrato_extent_cents, 0) : '–'}</td>
      </tr>
    `).join('');

    const seekAndPlay = (idx) => {
      const note = notes[idx];
      if (!note) return;
      audio.currentTime = note.start_sec;
      audio.play();
    };

    $all('tr.clickable-row', tbody).forEach((row) => {
      const idx = Number(row.dataset.idx);
      row.addEventListener('click', () => seekAndPlay(idx));
      row.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          seekAndPlay(idx);
        }
      });
    });
  }

  // ---------------------------------------------------------------------
  // Tab 4: Download (YouTube via yt-dlp)
  // ---------------------------------------------------------------------
  function initDownloadTab() {
    const formatSelect = $('#download-format');
    const qualitySelect = $('#download-quality');
    const btn = $('#download-btn');
    const urlInput = $('#download-url');
    if (!formatSelect || !qualitySelect || !btn || !urlInput) return;

    const updateQualityEnabled = () => {
      const enabled = formatSelect.value === 'mp3' || formatSelect.value === 'm4a';
      qualitySelect.disabled = !enabled;
    };
    formatSelect.addEventListener('change', updateQualityEnabled);
    updateQualityEnabled();

    btn.addEventListener('click', async () => {
      const url = urlInput.value.trim();
      if (!url) {
        alert('Enter a YouTube URL first.');
        return;
      }
      const format = formatSelect.value;
      const payload = { url, format };
      if (!qualitySelect.disabled) payload.quality = qualitySelect.value;

      btn.disabled = true;
      $('#download-progress-wrap').hidden = false;
      $('#download-progress-error').hidden = true;
      $('#download-done-wrap').hidden = true;

      try {
        const res = await fetchJSON('/api/download', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
        });
        if (res.started) {
          startDownloadPolling();
        } else {
          alert(res.reason || 'Could not start download (already running?)');
          btn.disabled = false;
          startDownloadPolling();
        }
      } catch (e) {
        alert(`Failed to start download: ${e.message}`);
        btn.disabled = false;
      }
    });

    $('#download-goto-analyze-btn')?.addEventListener('click', () => {
      switchTab('analyze');
    });
  }

  function startDownloadPolling() {
    if (state.downloadTimer) return; // already polling
    const poll = async () => {
      try {
        const progress = await fetchJSON('/api/download/progress');
        renderDownloadProgress(progress);
        if (progress.running) {
          state.downloadTimer = setTimeout(poll, 1000);
        } else {
          state.downloadTimer = null;
          $('#download-btn').disabled = false;
        }
      } catch (e) {
        console.error('Download progress poll failed', e);
        state.downloadTimer = null;
        $('#download-btn').disabled = false;
      }
    };
    poll();
  }

  function renderDownloadProgress(progress) {
    const wrap = $('#download-progress-wrap');
    const fill = $('#download-progress-fill');
    const text = $('#download-progress-text');
    const errEl = $('#download-progress-error');
    const doneWrap = $('#download-done-wrap');
    if (!wrap) return;
    wrap.hidden = false;

    const pct = Number.isFinite(progress.percent) ? progress.percent : 0;
    fill.style.width = `${Math.max(0, Math.min(100, pct))}%`;

    const stageLabels = {
      starting: 'Starting…',
      downloading: 'Downloading',
      converting: 'Converting',
      done: 'Done',
      error: 'Error',
    };
    const stageLabel = stageLabels[progress.stage] || progress.stage || '';
    const title = progress.title ? ` — ${escapeHTML(progress.title)}` : '';
    text.textContent = progress.running || progress.stage
      ? `${stageLabel}${title} (${pct}%)`
      : 'Idle.';

    if (progress.stage === 'error' && progress.error) {
      errEl.hidden = false;
      errEl.textContent = progress.error;
    } else {
      errEl.hidden = true;
    }

    if (progress.stage === 'done') {
      doneWrap.hidden = false;
      $('#download-done-text').textContent = `Added ‘${progress.title || 'the song'}’ — go to Analyze to include it.`;
      // Downloaded songs need to show up in the Analyze tab; the tab already
      // rescans via GET /api/songs on show, but refresh state now too.
      loadSongsList();
    } else {
      doneWrap.hidden = true;
    }
  }

  // ---------------------------------------------------------------------
  // Init
  // ---------------------------------------------------------------------
  async function init() {
    initTabs();
    initSongModeToggle();
    initAnalyzeTab();
    initDownloadTab();

    await loadSongsList();
    await loadOverview();
    await initDetailTab();

    // If a batch happens to already be running (e.g. started before page load),
    // pick up polling immediately.
    try {
      const progress = await fetchJSON('/api/progress');
      if (progress.running) {
        $('#progress-wrap').hidden = false;
        $('#analyze-all-btn').disabled = true;
        renderProgress(progress);
        startProgressPolling();
      }
    } catch (_) {
      /* ignore */
    }
  }

  document.addEventListener('DOMContentLoaded', init);
})();
