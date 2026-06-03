const i18n = {
      zh: {appTitle:'影像分析儀表板', start:'啟動', stop:'停止', mode:'功能模式', source:'來源', video:'影片', camera:'本地 Camera', rtspUrl:'RTSP URL', latency:'延遲 ms', rtspProtocol:'連線方式', videoFile:'影片檔案', selectVideo:'選擇影片', cameraId:'Camera ID', framerate:'幀率', width:'寬度', height:'高度', applySource:'套用來源', uploadVideo:'上傳影片', singlePlayback:'單次播放', upload:'上傳', rtspScan:'RTSP 掃描', scan:'掃描', liveView:'即時畫面', liveIdleTitle:'Pipeline 閒置', liveIdleCopy:'啟動 Pipeline 後會顯示即時畫面。', pipeline:'Pipeline', frames:'畫面數', metadata:'Metadata', eventsToday:'今日事件', events:'事件', time:'時間', class:'類別', confidence:'信心值', snapshot:'截圖', close:'關閉', running:'運行中', stopped:'已停止', scanning:'掃描中...', noRtsp:'沒有找到 RTSP port', debug:'除錯', debugToggleShow:'Debug', debugToggleHide:'關閉 Debug', sidebarToggleShow:'顯示側欄', sidebarToggleHide:'隱藏側欄', refresh:'重新整理', copyDebug:'複製 Debug', copied:'已複製', copyFailed:'無法自動複製，已選取文字', activeMode:'模式', frameAge:'畫面延遲', lastFrame:'最後畫面', frameSize:'畫面 bytes', busType:'Bus 類型', busSource:'Bus 來源', error:'錯誤', lastBus:'最後 bus 訊息', pipelineLaunch:'Pipeline 字串', sourceConfig:'來源設定', statusJson:'Status JSON', previewFps:'預覽 FPS', previewSettings:'Web 預覽 FPS', videoPreviewFps:'影片 FPS', rtspPreviewFps:'RTSP FPS', heavyPreviewFps:'重模式 FPS', applyPreview:'套用 FPS', autoRestartSettings:'自動重啟', autoRestartEnabled:'來源錯誤自動重啟', autoRestartMaxAttempts:'最大次數', autoRestartInitialDelay:'初始延遲秒', autoRestartMaxDelay:'最大延遲秒', applyAutoRestart:'套用重啟設定', parallelObject:'物件偵測', parallelClassification:'影像分類', parallelSegmentation:'語意分割', parallelDepth:'單目深度', clearEvents:'清除', clearEventsFailed:'清除失敗', clearEventsConfirm:'確定要清除所有事件紀錄？', showDebug:'顯示 Debug', hideDebug:'隱藏 Debug', showMore:'顯示更多', currentMode:'使用功能', currentSource:'來源', currentState:'狀態', paused:'暫停', forceRestart:'強制重啟', restartWarningTitle:'警告', restartWarningBody:'這會中斷目前串流與所有連線，並重新啟動整個 Flask 服務。', restartWarningConfirm:'請確認現在沒有正在進行的重要操作。', cancel:'取消', confirmRestart:'確認重啟', restarting:'正在重啟 Flask...', restartFailed:'重啟失敗', modelConfig:'模型設定', eventManager:'事件管理'},
      en: {appTitle:'Video Analytics Dashboard', start:'Start', stop:'Stop', mode:'Mode', source:'Source', video:'Video', camera:'Local Camera', rtspUrl:'RTSP URL', latency:'Latency ms', rtspProtocol:'Transport', videoFile:'Video file', selectVideo:'Select video', cameraId:'Camera ID', framerate:'Framerate', width:'Width', height:'Height', applySource:'Apply Source', uploadVideo:'Upload video', singlePlayback:'Single playback', upload:'Upload', rtspScan:'RTSP Scan', scan:'Scan', liveView:'Live View', liveIdleTitle:'Pipeline idle', liveIdleCopy:'Start the pipeline to preview the camera stream.', pipeline:'Pipeline', frames:'Frames', metadata:'Metadata', eventsToday:'Events Today', events:'Events', time:'Time', class:'Class', confidence:'Confidence', snapshot:'Snapshot', close:'Close', running:'RUNNING', stopped:'STOPPED', scanning:'Scanning...', noRtsp:'No open RTSP ports', debug:'Debug', debugToggleShow:'Debug', debugToggleHide:'Hide Debug', sidebarToggleShow:'Show Sidebar', sidebarToggleHide:'Hide Sidebar', refresh:'Refresh', copyDebug:'Copy Debug', copied:'Copied', copyFailed:'Auto copy failed; text selected', activeMode:'Mode', frameAge:'Frame age', lastFrame:'Last frame', frameSize:'Frame bytes', busType:'Bus type', busSource:'Bus source', error:'Error', lastBus:'Last bus message', pipelineLaunch:'Pipeline launch', sourceConfig:'Source config', statusJson:'Status JSON', previewFps:'Preview FPS', previewSettings:'Web Preview FPS', videoPreviewFps:'Video FPS', rtspPreviewFps:'RTSP FPS', heavyPreviewFps:'Heavy Mode FPS', applyPreview:'Apply FPS', autoRestartSettings:'Auto Restart', autoRestartEnabled:'Restart on source errors', autoRestartMaxAttempts:'Max attempts', autoRestartInitialDelay:'Initial delay sec', autoRestartMaxDelay:'Max delay sec', applyAutoRestart:'Apply Restart', parallelObject:'Object Detection', parallelClassification:'Image Classification', parallelSegmentation:'Semantic Segmentation', parallelDepth:'Mono Depth', clearEvents:'Clear', clearEventsFailed:'Clear failed', clearEventsConfirm:'Clear all event records?', showDebug:'Show Debug', hideDebug:'Hide Debug', showMore:'Show more', currentMode:'Mode in use', currentSource:'Source', currentState:'State', paused:'PAUSED', forceRestart:'Force Restart', restartWarningTitle:'Warning', restartWarningBody:'This interrupts the current stream and all connections, then restarts the Flask service.', restartWarningConfirm:'Confirm that no important operation is currently running.', cancel:'Cancel', confirmRestart:'Confirm Restart', restarting:'Restarting Flask...', restartFailed:'Restart failed', modelConfig:'Model Config', eventManager:'Event Manager'}
    };
    let lang = localStorage.getItem('lang') || 'zh';
    const runPill = document.getElementById('run-pill');
    let latestDebugPayload = {};
    let lastEventsSignature = "";
    let eventLimit = 10;
    const renderedPreviewFps = JSON.parse(document.querySelector(".page").dataset.previewFps || "{}");
    let previewIntervalMs = 160;
    let liveFrameTimer = null;
    const appShell = document.querySelector(".app-shell");
    const sideNav = document.getElementById("side-nav");
    const sidebarToggle = document.getElementById("sidebar-toggle");
    const sidebarRestore = document.getElementById("sidebar-restore");
    const debugCard = document.querySelector(".debug-card");
    const debugToggle = document.getElementById("debug-toggle");
    const debugNavLink = document.getElementById("debug-nav-link");
    const themeSelect = document.getElementById("theme-select");
    const themeChoices = ["dark", "light-clean", "light-sky", "light-mint"];
    let sidebarVisible = localStorage.getItem("sidebarVisible") !== "false";
    let debugVisible = localStorage.getItem("debugVisible") === "true";
    let dashboardTheme = localStorage.getItem("dashboardTheme") || "dark";
    if (!themeChoices.includes(dashboardTheme)) dashboardTheme = "dark";

    function setSidebarVisible(visible) {
      sidebarVisible = visible;
      localStorage.setItem("sidebarVisible", visible ? "true" : "false");
      if (appShell) appShell.classList.toggle("sidebar-hidden", !visible);
      if (sideNav) {
        sideNav.hidden = !visible;
        sideNav.style.display = visible ? "" : "none";
      }
      const hideLabel = i18n[lang].sidebarToggleHide;
      const showLabel = i18n[lang].sidebarToggleShow;
      if (sidebarToggle) {
        sidebarToggle.setAttribute("aria-expanded", visible ? "true" : "false");
        sidebarToggle.setAttribute("aria-label", hideLabel);
        sidebarToggle.title = hideLabel;
      }
      if (sidebarRestore) {
        sidebarRestore.hidden = visible;
        sidebarRestore.style.display = visible ? "none" : "grid";
        sidebarRestore.setAttribute("aria-expanded", visible ? "true" : "false");
        sidebarRestore.setAttribute("aria-label", showLabel);
        sidebarRestore.title = showLabel;
      }
    }

    function setDebugVisible(visible) {
      debugVisible = visible;
      localStorage.setItem("debugVisible", visible ? "true" : "false");
      if (debugCard) debugCard.hidden = !visible;
      if (debugNavLink) {
        debugNavLink.hidden = !visible;
        debugNavLink.style.display = visible ? "" : "none";
        debugNavLink.setAttribute("aria-hidden", visible ? "false" : "true");
        if (visible) debugNavLink.removeAttribute("tabindex");
        else {
          debugNavLink.setAttribute("tabindex", "-1");
          debugNavLink.classList.remove("active");
          debugNavLink.removeAttribute("aria-current");
        }
      }
      if (debugToggle) {
        debugToggle.classList.toggle("active", visible);
        debugToggle.setAttribute("aria-pressed", visible ? "true" : "false");
        debugToggle.textContent = i18n[lang][visible ? "debugToggleHide" : "debugToggleShow"];
      }
    }

    function setDashboardTheme(theme) {
      dashboardTheme = themeChoices.includes(theme) ? theme : "dark";
      localStorage.setItem("dashboardTheme", dashboardTheme);
      if (dashboardTheme === "dark") document.body.removeAttribute("data-theme");
      else document.body.dataset.theme = dashboardTheme;
      if (themeSelect) themeSelect.value = dashboardTheme;
    }

    function applyLang() {
      document.documentElement.lang = lang === 'zh' ? 'zh-Hant' : 'en';
      document.getElementById('lang-btn').textContent = lang === 'zh' ? 'EN' : '中';
      document.querySelectorAll('[data-i18n]').forEach(el => { el.textContent = i18n[lang][el.dataset.i18n] || el.textContent; });
      document.querySelectorAll('[data-zh][data-en]').forEach(el => { el.textContent = lang === 'zh' ? el.dataset.zh : el.dataset.en; });
      if (themeSelect) {
        themeSelect.querySelectorAll("[data-zh][data-en]").forEach(option => { option.textContent = lang === "zh" ? option.dataset.zh : option.dataset.en; });
        themeSelect.setAttribute("aria-label", lang === "zh" ? "主題" : "Theme");
      }
      updateRunPill(runPill.dataset.i18nState || 'stopped');
      setSidebarVisible(sidebarVisible);
      setDebugVisible(debugVisible);
      setDashboardTheme(dashboardTheme);
    }
    document.getElementById('lang-btn').addEventListener('click', () => { lang = lang === 'zh' ? 'en' : 'zh'; localStorage.setItem('lang', lang); applyLang(); });
    if (themeSelect) themeSelect.addEventListener("change", () => setDashboardTheme(themeSelect.value));
    if (sidebarToggle) sidebarToggle.addEventListener("click", () => setSidebarVisible(false));
    if (sidebarRestore) sidebarRestore.addEventListener("click", () => setSidebarVisible(true));
    debugToggle.addEventListener("click", () => setDebugVisible(!debugVisible));

    const sourceType = document.getElementById('source_type');
    function selectSource(type) {
      sourceType.value = type;
      document.querySelectorAll('.source-tab').forEach(btn => btn.classList.toggle('active', btn.dataset.source === type));
      document.querySelectorAll('.source-panel').forEach(panel => panel.classList.toggle('active', panel.id === 'panel-' + type));
    }
    document.querySelectorAll('.source-tab').forEach(btn => btn.addEventListener('click', () => selectSource(btn.dataset.source)));
    selectSource(['rtsp','video','camera'].includes(sourceType.value) ? sourceType.value : 'rtsp');

    function updateRunPill(state) {
      runPill.dataset.i18nState = state;
      runPill.textContent = i18n[lang][state] || state;
      runPill.className = 'pill ' + (state === 'running' ? 'running' : 'stopped');
      document.getElementById("start-btn").disabled = state === "running";
      document.getElementById("stop-btn").disabled = state !== "running";
    }

    function fpsToInterval(fps, fallback) {
      const value = Number(fps);
      if (!Number.isFinite(value) || value <= 0) return fallback;
      return Math.max(33, Math.round(1000 / value));
    }
    function updatePreviewInterval(status) {
      const mode = status.active_mode || '';
      const source = status.source || {};
      const config = status.preview_fps_config || renderedPreviewFps || {};
      const heavy = ['POSE_DETECTION', 'SEGMENTATION', 'MONO_DEPTH', 'PARALLEL'].includes(mode);
      previewIntervalMs = heavy ? fpsToInterval(config.heavy, 200) : fpsToInterval(source.type === 'video' ? config.video : config.rtsp, source.type === 'video' ? 50 : 80);
    }

    function formatSource(source) {
      source = source || {};
      if (source.type === "video") return "Video: " + (source.video_path || "-");
      if (source.type === "camera") return "Camera: " + (source.camera_id || 0);
      return "RTSP: " + (source.rtsp_url || "-");
    }

    function onlineStateKey(status) {
      const pipelineState = String(status.pipeline_state || "").toUpperCase();
      if (pipelineState === "ERROR" || status.last_error_message || status.model_switch_error) return "error";
      return status.running ? "running" : "paused";
    }

    function renderOnlineStatus(status) {
      const state = onlineStateKey(status);
      const stateElement = document.getElementById("online-state");
      document.getElementById("online-mode").textContent = status.active_model_name || status.active_mode || "-";
      document.getElementById("online-source").textContent = formatSource(status.source);
      stateElement.textContent = i18n[lang][state] || state;
      stateElement.className = "online-state " + state;
    }

    async function refreshStatus() {
      try {
        const statusRes = await fetch('/status', {cache:'no-store'});
        const status = await statusRes.json();
        renderOnlineStatus(status);
        updateRunPill(status.running ? "running" : "stopped");
        document.body.classList.toggle('parallel-mode', status.active_mode === 'PARALLEL');
        document.getElementById('pipeline-state').textContent = status.pipeline_state || '-';
        document.getElementById('frame-count').textContent = status.frame_count || 0;
        document.getElementById('preview-fps').textContent = status.preview_fps ? Number(status.preview_fps).toFixed(1) : '0';
        updatePreviewInterval(status);
        renderDebug(status);
        setLiveIdleState(status);
      } catch (err) {
        document.getElementById('pipeline-state').textContent = 'OFFLINE';
        const stateElement = document.getElementById("online-state");
        document.getElementById("online-mode").textContent = "-";
        document.getElementById("online-source").textContent = "-";
        stateElement.textContent = i18n[lang].error || "ERROR";
        stateElement.className = "online-state error";
        document.getElementById("start-btn").disabled = false;
        document.getElementById("stop-btn").disabled = true;
        setLiveIdleState(null, true);
      }
    }
    function renderDebug(status) {
      const lastBus = status.last_bus_message || {};
      latestDebugPayload = {
        captured_at: new Date().toISOString(),
        active_mode: status.active_mode,
        pipeline_state: status.pipeline_state,
        running: status.running,
        frame_count: status.frame_count,
        preview_fps: status.preview_fps,
        preview_fps_config: status.preview_fps_config,
        auto_restart: status.auto_restart,
        auto_restart_count: status.auto_restart_count,
        last_restart_reason: status.last_restart_reason,
        last_restart_time: status.last_restart_time,
        frame_age_seconds: status.frame_age_seconds,
        latest_frame_size: status.latest_frame_size,
        last_frame_time: status.last_frame_time,
        enable_wayland_display: status.enable_wayland_display,
        last_error_message: status.last_error_message,
        model_switch_error: status.model_switch_error,
        metadata_count: status.metadata_count,
        last_metadata_time: status.last_metadata_time,
        metadata_parse_error: status.metadata_parse_error,
        last_detection_summary: status.last_detection_summary,
        source: status.source,
        effective_rtsp_protocol: status.effective_rtsp_protocol,
        last_bus_message: status.last_bus_message,
        bus_messages: status.bus_messages,
        pipeline_description: status.pipeline_description,
        latest_metadata_raw: status.latest_metadata_raw,
        latest_metadata_json: status.latest_metadata_json
      };
      document.getElementById("debug-mode").textContent = status.active_mode || "-";
      document.getElementById("debug-state").textContent = status.pipeline_state || "-";
      document.getElementById("debug-frame-age").textContent = formatAge(status.frame_age_seconds);
      document.getElementById("debug-last-frame").textContent = status.last_frame_time || "-";
      document.getElementById("debug-frame-size").textContent = status.latest_frame_size || 0;
      document.getElementById("debug-preview-fps").textContent = status.preview_fps ? Number(status.preview_fps).toFixed(1) : "0";
      document.getElementById("debug-metadata-count").textContent = status.metadata_count || 0;
      document.getElementById("debug-bus-type").textContent = lastBus.type || "-";
      document.getElementById("debug-bus-source").textContent = lastBus.source || "-";
      document.getElementById("debug-error").textContent = status.last_error_message || status.model_switch_error || status.metadata_parse_error || "-";
      document.getElementById("debug-bus").textContent = JSON.stringify(status.bus_messages || [], null, 2);
      document.getElementById("debug-pipeline").textContent = status.pipeline_description || "";
      document.getElementById("debug-source").textContent = JSON.stringify(status.source || {}, null, 2);
      document.getElementById("debug-metadata").textContent = JSON.stringify(status.latest_metadata_json || status.latest_metadata_raw || {}, null, 2);
      document.getElementById("debug-status").textContent = JSON.stringify(latestDebugPayload, null, 2);
    }
    function formatAge(value) {
      if (value === null || value === undefined) return "-";
      const number = Number(value);
      if (!Number.isFinite(number)) return "-";
      return number < 10 ? number.toFixed(2) + "s" : number.toFixed(1) + "s";
    }

    async function refreshEvents() {
      try {
        const res = await fetch("/api/events?limit=" + eventLimit, {cache:"no-store"});
        const data = await res.json();
        document.getElementById("event-count").textContent = data.event_count_today || 0;
        const events = data.events || [];
        const signature = JSON.stringify([eventLimit, data.event_count_today || 0, events.map(event => [event.id, event.created_at, event.mode_id, event.snapshot_path])]);
        if (signature !== lastEventsSignature) {
          lastEventsSignature = signature;
          renderEvents(events);
        }
        const loadMore = document.getElementById("load-more-events");
        if (loadMore) loadMore.hidden = events.length >= (data.event_count || 0);
      } catch (err) {
        console.warn("events refresh failed", err);
      }
    }

    function renderEvents(events) {
      document.getElementById('events-body').innerHTML = events.map(event => {
        const conf = event.confidence === null || event.confidence === undefined ? '-' : Number(event.confidence).toFixed(2);
        const snapshotSrc = event.snapshot_path ? `/${event.snapshot_path}` : "";
        const snap = snapshotSrc ? `<button class="snapshot-button" type="button" data-snapshot-src="${escapeHtml(snapshotSrc)}"><img class="snapshot" src="${escapeHtml(snapshotSrc)}" alt=""></button>` : "-";
        return `<tr><td>${escapeHtml(event.created_at || "")}</td><td>${escapeHtml(event.mode_id || "-")}</td><td>${escapeHtml(event.class_name || "")}</td><td>${conf}</td><td>${snap}</td></tr>`;
      }).join('');
    }
    function escapeHtml(value) { return String(value).replace(/[&<>'"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[c])); }

    document.getElementById("load-more-events").addEventListener("click", () => {
      eventLimit += 10;
      lastEventsSignature = "";
      refreshEvents();
    });

    document.getElementById("clear-events").addEventListener("click", async () => {
      if (!window.confirm(i18n[lang].clearEventsConfirm)) return;
      const button = document.getElementById("clear-events");
      button.disabled = true;
      try {
        const res = await fetch("/api/events/clear", {method:"POST"});
        const data = await res.json();
        if (!res.ok || !data.ok) throw new Error(data.error || i18n[lang].clearEventsFailed);
        eventLimit = 10;
        lastEventsSignature = "";
        renderEvents([]);
        document.getElementById("event-count").textContent = "0";
        document.getElementById("load-more-events").hidden = true;
      } catch (err) {
        window.alert(err.message || i18n[lang].clearEventsFailed);
      } finally {
        button.disabled = false;
      }
    });

    document.getElementById('scan-btn').addEventListener('click', async () => {
      const button = document.getElementById('scan-btn');
      const results = document.getElementById('scan-results');
      button.disabled = true;
      results.textContent = i18n[lang].scanning;
      try {
        const subnet = document.getElementById('scan-subnet').value.trim();
        const res = await fetch('/api/rtsp/scan', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({subnet})});
        const data = await res.json();
        if (!data.ok) throw new Error(data.error || 'scan failed');
        results.innerHTML = (data.candidates || []).slice(0, 30).map(url => `<button class="candidate" type="button" data-url="${escapeHtml(url)}">${escapeHtml(url)}</button>`).join('') || i18n[lang].noRtsp;
      } catch (err) { results.textContent = err.message; }
      finally { button.disabled = false; }
    });
    document.getElementById('scan-results').addEventListener('click', event => {
      const button = event.target.closest('.candidate');
      if (!button) return;
      selectSource('rtsp');
      document.getElementById('rtsp_url').value = button.dataset.url;
    });

    const dialog = document.getElementById('viewer-dialog');
    const liveImg = document.getElementById('live-img');
    const modalImg = document.getElementById("modal-img");
    let modalMode = "live";
    let livePreviewIdle = true;
    function isLiveIdleStatus(status) {
      if (!status) return true;
      const pipelineState = String(status.pipeline_state || "").toUpperCase();
      return !status.running || ["IDLE", "NULL", "STOPPED"].includes(pipelineState);
    }
    function setLiveIdleState(status, forcedIdle) {
      const frame = liveImg.closest(".preview-frame");
      if (!frame) return;
      const nextIdle = forcedIdle === undefined ? isLiveIdleStatus(status) : Boolean(forcedIdle);
      const wasIdle = livePreviewIdle;
      livePreviewIdle = nextIdle;
      frame.classList.toggle("is-idle", nextIdle);
      const modalFrame = modalImg.closest(".preview-frame");
      if (modalFrame && dialog.open && modalMode === "live") modalFrame.classList.toggle("is-idle", nextIdle);
      if (nextIdle) {
        window.clearTimeout(liveFrameTimer);
        liveImg.removeAttribute("src");
        if (dialog.open && modalMode === "live") modalImg.removeAttribute("src");
      } else if (wasIdle) {
        scheduleLiveFrame(0);
      }
    }
    function fitPreviewFrames() {
      document.querySelectorAll(".viewer, .modal-viewer").forEach(container => {
        const frame = container.querySelector(".preview-frame");
        if (!frame) return;
        const style = window.getComputedStyle(container);
        const innerWidth = container.clientWidth - parseFloat(style.paddingLeft || 0) - parseFloat(style.paddingRight || 0);
        const innerHeight = container.clientHeight - parseFloat(style.paddingTop || 0) - parseFloat(style.paddingBottom || 0);
        if (innerWidth <= 0 || innerHeight <= 0) return;
        const ratio = 16 / 9;
        let width = Math.min(innerWidth, innerHeight * ratio);
        let height = width / ratio;
        if (height > innerHeight) {
          height = innerHeight;
          width = height * ratio;
        }
        frame.style.width = Math.floor(width) + "px";
        frame.style.height = Math.floor(height) + "px";
      });
    }
    const previewResizeObserver = "ResizeObserver" in window ? new ResizeObserver(fitPreviewFrames) : null;
    document.querySelectorAll(".viewer, .modal-viewer").forEach(element => previewResizeObserver && previewResizeObserver.observe(element));
    window.addEventListener("resize", fitPreviewFrames);
    liveImg.addEventListener("load", fitPreviewFrames);
    modalImg.addEventListener("load", fitPreviewFrames);
    function scheduleLiveFrame(delay = previewIntervalMs) {
      window.clearTimeout(liveFrameTimer);
      liveFrameTimer = window.setTimeout(updateLiveFrame, delay);
    }
    function updateLiveFrame() {
      if (livePreviewIdle) return;
      const url = '/latest_frame.jpg?t=' + Date.now();
      liveImg.onload = () => scheduleLiveFrame();
      liveImg.onerror = () => {
        liveImg.removeAttribute("src");
        scheduleLiveFrame(Math.max(previewIntervalMs, 500));
      };
      liveImg.src = url;
      if (dialog.open && modalMode === "live") modalImg.src = url;
    }
    document.getElementById('expand-btn').addEventListener('click', () => {
      modalMode = 'live';
      dialog.dataset.modalMode = 'live';
      const modalFrame = modalImg.closest(".preview-frame");
      if (modalFrame) modalFrame.classList.toggle("is-idle", livePreviewIdle);
      dialog.showModal();
      if (livePreviewIdle) modalImg.removeAttribute("src");
      else modalImg.src = liveImg.currentSrc || liveImg.src;
      requestAnimationFrame(fitPreviewFrames);
      updateLiveFrame();
    });
    document.getElementById('close-dialog').addEventListener('click', () => { dialog.close(); modalImg.removeAttribute('src'); modalImg.closest(".preview-frame")?.classList.remove("is-idle"); dialog.dataset.modalMode = ''; });

    document.getElementById("events-body").addEventListener("click", event => {
      const button = event.target.closest(".snapshot-button");
      if (!button) return;
      modalMode = "snapshot";
      dialog.dataset.modalMode = "snapshot";
      modalImg.closest(".preview-frame")?.classList.remove("is-idle");
      modalImg.src = button.dataset.snapshotSrc;
      dialog.showModal();
      requestAnimationFrame(fitPreviewFrames);
    });

    const restartDialog = document.getElementById("restart-dialog");
    const restartState = document.getElementById("restart-state");
    const confirmRestart = document.getElementById("confirm-restart");
    function closeRestartDialog() {
      restartDialog.close();
      restartState.textContent = "";
      confirmRestart.disabled = false;
    }
    document.getElementById("restart-flask").addEventListener("click", () => {
      restartState.textContent = "";
      confirmRestart.disabled = false;
      restartDialog.showModal();
    });
    document.getElementById("cancel-restart").addEventListener("click", closeRestartDialog);
    document.getElementById("cancel-restart-x").addEventListener("click", closeRestartDialog);
    confirmRestart.addEventListener("click", async () => {
      confirmRestart.disabled = true;
      restartState.textContent = i18n[lang].restarting;
      try {
        const res = await fetch("/admin/restart", {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({confirm:true})});
        if (!res.ok) throw new Error(i18n[lang].restartFailed);
        window.setTimeout(() => window.location.reload(), 2500);
      } catch (err) {
        restartState.textContent = err.message || i18n[lang].restartFailed;
        confirmRestart.disabled = false;
      }
    });

    document.getElementById("refresh-debug").addEventListener("click", refreshStatus);
    async function copyText(text) {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
        return true;
      }
      const textarea = document.createElement("textarea");
      textarea.value = text;
      textarea.setAttribute("readonly", "");
      textarea.style.position = "fixed";
      textarea.style.top = "-1000px";
      textarea.style.left = "-1000px";
      document.body.appendChild(textarea);
      textarea.focus();
      textarea.select();
      let ok = false;
      try {
        ok = document.execCommand("copy");
      } finally {
        document.body.removeChild(textarea);
      }
      return ok;
    }
    function showCopyState(key) {
      const state = document.getElementById("copy-debug-state");
      state.textContent = i18n[lang][key] || "";
      window.clearTimeout(showCopyState.timer);
      showCopyState.timer = window.setTimeout(() => { state.textContent = ""; }, 2600);
    }
    document.getElementById("copy-debug").addEventListener("click", async () => {
      const text = JSON.stringify(latestDebugPayload, null, 2);
      try {
        const ok = await copyText(text);
        if (!ok) throw new Error("copy command failed");
        showCopyState("copied");
      } catch (err) {
        console.warn("clipboard unavailable", err);
        const debugStatus = document.getElementById("debug-status");
        const range = document.createRange();
        range.selectNodeContents(debugStatus);
        const selection = window.getSelection();
        selection.removeAllRanges();
        selection.addRange(range);
        showCopyState("copyFailed");
      }
    });

    applyLang();
    refreshStatus();
    refreshEvents();
    fitPreviewFrames();
    scheduleLiveFrame(0);
    setInterval(refreshStatus, 1200);
    setInterval(refreshEvents, 5000);

(function () {
      const extraI18n = {
        zh: {navSubtitle:'邊緣 AI 維運',navOverview:'總覽',navLive:'即時',navEvents:'事件',navAnalytics:'分析',navHealth:'健康',navSettings:'設定',modelConfig:'模型設定', eventManager:'事件管理',overviewKicker:'Fleet 總覽',overviewTitle:'即時影像 AI 分析',overviewCopy:'集中監控影像來源健康、推論模式與偵測事件。',loading:'載入中',alertsIdle:'告警閒置',inferenceIdle:'推論閒置',statusLoading:'Runtime 狀態載入中',statusLoadingCopy:'等待下一次 camera runtime 狀態輪詢。',liveBrowserRate:'瀏覽器串流速率',freshness:'最後 JPEG 新鮮度',eventCountHelp:'今日偵測紀錄',sinceStart:'Pipeline 啟動後累計',metadataHelp:'Parser buffer 數',activeModel:'目前模型 profile',lastDetection:'最後偵測',fromMetadata:'來自 metadata parser',cameraDetail:'來源詳細',runtimeDetail:'Runtime 詳細',modelPath:'Model path',labelPath:'Label path',module:'Module',confidenceThreshold:'Confidence',alertsEvents:'告警與事件',emptyEvents:'目前沒有偵測事件。',classSummary:'類別摘要',analyticsKicker:'分析',analyticsTitle:'今日概覽',analyticsCopy:'只使用既有事件與 metadata 欄位，不顯示合成後端資料。',eventDistribution:'事件分布',emptyAnalytics:'今天尚無類別活動。',healthKicker:'裝置與模型健康',healthTitle:'Runtime 健康',streamHealth:'串流健康',modelHealth:'模型健康',settingsKicker:'設定',settingsTitle:'維運控制',settingsCopy:'模式、來源與預覽設定沿用既有表單與路由。',online:'ONLINE',offline:'OFFLINE',degraded:'DEGRADED',alerting:'ALERTING',processing:'PROCESSING',idle:'IDLE',statusOnline:'串流運行中',statusOnlineCopy:'Camera runtime 正在回傳影像與狀態。',hardwareKicker:'硬體',hardwareMetricsTitle:'硬體指標',hardwareMetricsCopy:'即時折線圖顯示 SOC、GPU、MEM、NSP 溫度與 CPU 總頻率。',temperatureTrend:'溫度趨勢',freqTrend:'總頻率趨勢',statusIdle:'Pipeline 閒置',statusIdleCopy:'Pipeline 已停止，可從右上角啟動。',statusProcessing:'Pipeline 啟動中',statusProcessingCopy:'Runtime 已啟動，等待第一個影像 frame。',statusDegraded:'Runtime 降級',statusDegradedCopy:'偵測到 frame 延遲、低 FPS 或 metadata 解析問題。',statusAlerting:'需要注意',statusAlertingCopy:'Runtime 回報錯誤或事件告警，請檢查健康與事件區。'},
        en: {navSubtitle:'Edge operations',navOverview:'Overview',navLive:'Live',navEvents:'Events',navAnalytics:'Analytics',navHealth:'Health',navSettings:'Settings',modelConfig:'Model Config', eventManager:'Event Manager',overviewKicker:'Fleet overview',overviewTitle:'Live Video AI Analysis',overviewCopy:'Monitor video source health, inference mode, and detection events from one operations-focused console.',loading:'Loading',alertsIdle:'Alerts idle',inferenceIdle:'Inference idle',statusLoading:'Runtime status loading',statusLoadingCopy:'Waiting for the next status poll from the camera runtime.',liveBrowserRate:'Browser stream rate',freshness:'Freshness from last JPEG',eventCountHelp:'Detection records today',sinceStart:'Since pipeline start',metadataHelp:'Parser buffers',activeModel:'Active model profile',lastDetection:'Last detection',fromMetadata:'From metadata parser',cameraDetail:'Source Detail',runtimeDetail:'Runtime Detail',modelPath:'Model path',labelPath:'Label path',module:'Module',confidenceThreshold:'Confidence',alertsEvents:'Alerts and events',emptyEvents:'No detection events yet.',classSummary:'Class Summary',analyticsKicker:'Analytics',analyticsTitle:'Today at a glance',analyticsCopy:'Uses existing event and metadata fields only; no synthetic backend values are shown.',eventDistribution:'Event distribution',emptyAnalytics:'No class activity recorded today.',healthKicker:'Device and model health',healthTitle:'Runtime health',streamHealth:'Stream health',modelHealth:'Model health',settingsKicker:'Settings',settingsTitle:'Operations controls',settingsCopy:'Mode, source, and preview configuration use the existing forms and routes.',online:'ONLINE',offline:'OFFLINE',degraded:'DEGRADED',alerting:'ALERTING',processing:'PROCESSING',idle:'IDLE',statusOnline:'Stream online',statusOnlineCopy:'Camera runtime is returning frames and status updates.',hardwareKicker:'Hardware',hardwareMetricsTitle:'Hardware Metrics',hardwareMetricsCopy:'Live trend charts for SOC, GPU, MEM, NSP temperature and aggregate CPU frequency.',temperatureTrend:'Temperature Trend',freqTrend:'Total Frequency Trend',statusIdle:'Pipeline idle',statusIdleCopy:'Pipeline is stopped and can be started from the top controls.',statusProcessing:'Pipeline processing',statusProcessingCopy:'Runtime is running and waiting for the first camera frame.',statusDegraded:'Runtime degraded',statusDegradedCopy:'Frame age, low FPS, or metadata parser health needs attention.',statusAlerting:'Attention required',statusAlertingCopy:'Runtime reported an error or event alert; inspect health and events.'}
      };
      Object.assign(i18n.zh, extraI18n.zh);
      Object.assign(i18n.en, extraI18n.en);
      function text(id, value) { const el = document.getElementById(id); if (el) el.textContent = value; }
      function age(value) { const n = Number(value); if (!Number.isFinite(n)) return '-'; return n < 10 ? n.toFixed(2) + 's' : n.toFixed(1) + 's'; }
      function chip(id, state) { const el = document.getElementById(id); if (!el) return; el.className = 'status-chip ' + state; el.textContent = i18n[lang][state] || state; }
      function stateFrom(status) { const pipe = String(status.pipeline_state || '').toUpperCase(); const frameAge = Number(status.frame_age_seconds); if (pipe === 'ERROR' || status.last_error_message || status.model_switch_error) return 'alerting'; if (!status.running) return 'idle'; if (!status.frame_count) return 'processing'; if ((Number.isFinite(frameAge) && frameAge > 4) || status.metadata_parse_error || Number(status.preview_fps || 0) < 1) return 'degraded'; return 'online'; }
      async function refreshOpsShell() {
        try {
          const res = await fetch('/status', {cache:'no-store'});
          if (res.status === 403) throw new Error('permission'); if (!res.ok) throw new Error('offline');
          const status = await res.json();
          const state = stateFrom(status);
          chip('fleet-state-chip', state); chip('stream-state-label', state); chip('inference-state-chip', status.running ? state : 'idle');
          const eventsToday = Number((document.getElementById('event-count') || {}).textContent || 0);
          chip('alert-state-chip', eventsToday > 0 ? 'alerting' : 'idle');
          const overlay = document.getElementById('stream-overlay-state');
          if (overlay) { overlay.className = 'stream-state ' + state; overlay.firstElementChild.textContent = i18n[lang][state] || state; }
          const title = {online:'statusOnline',idle:'statusIdle',processing:'statusProcessing',degraded:'statusDegraded',alerting:'statusAlerting'}[state] || 'statusLoading';
          text('stream-alert-title', i18n[lang][title]); text('stream-alert-copy', i18n[lang][title + 'Copy']);
          text('frame-age', age(status.frame_age_seconds)); text('metadata-count', status.metadata_count || 0); text('summary-mode', status.active_model_name || status.active_mode || '-'); text('detection-summary', status.last_detection_summary || '-');
          text('model-path', status.model_path || '-'); text('label-path', status.label_path || '-'); text('model-module', status.detection_module || '-'); text('confidence-threshold', status.confidence_threshold == null ? '-' : status.confidence_threshold);
          text('health-last-frame', status.last_frame_time || '-'); text('health-frame-size', status.latest_frame_size || 0); text('health-bus-type', (status.last_bus_message || {}).type || '-'); text('health-error', status.last_error_message || status.model_switch_error || status.metadata_parse_error || '-'); text('health-mode', status.active_mode || '-'); text('health-metadata', status.metadata_count || 0); text('health-bus-source', (status.last_bus_message || {}).source || '-'); text('health-source', typeof formatSource === 'function' ? formatSource(status.source) : '-');
        } catch (err) { const denied = err.message === 'permission'; chip('fleet-state-chip', denied ? 'alerting' : 'offline'); chip('stream-state-label', denied ? 'alerting' : 'offline'); text('stream-alert-title', denied ? 'Permission denied' : (i18n[lang].offline || 'OFFLINE')); text('stream-alert-copy', denied ? 'The current user cannot read runtime status.' : 'Unable to reach /status.'); }
      }
      const originalRenderEvents = window.renderEvents || renderEvents;
      window.renderEvents = renderEvents = function(events) {
        if (!events.length) { document.getElementById('events-body').innerHTML = `<tr class="empty-row"><td colspan="5">${escapeHtml(i18n[lang].emptyEvents)}</td></tr>`; return; }
        originalRenderEvents(events);
      };
      const originalRefreshEvents = refreshEvents;
      refreshEvents = async function() {
        await originalRefreshEvents();
        try {
          const res = await fetch('/api/events?limit=200', {cache:'no-store'}); const data = await res.json(); const rows = data.class_summary_today || [];
          const html = rows.length ? rows.map(row => `<div class="class-bar"><strong>${escapeHtml(row.class_name || 'unknown')}</strong><span>${escapeHtml(row.count || 0)}</span></div>`).join('') : `<div class="state-block">${escapeHtml(i18n[lang].emptyAnalytics)}</div>`;
          const a = document.getElementById('class-summary'); const b = document.getElementById('analytics-summary'); if (a) a.innerHTML = html; if (b) b.innerHTML = html;
        } catch (err) {}
      };
      applyLang(); refreshOpsShell(); refreshEvents(); window.setInterval(refreshOpsShell, 1200); window.setInterval(refreshEvents, 5000);
    })();

(function () {
      const metricHistory = {temperature: [], freq: []};
      const maxMetricPoints = 48;
      const temperatureSeries = [
        {key:"soc", label:"SOC", color:"#60a5fa"},
        {key:"gpu", label:"GPU", color:"#f59e0b"},
        {key:"mem", label:"MEM", color:"#22c55e"},
        {key:"nsp", label:"NSP", color:"#a78bfa"}
      ];
      const freqSeries = [{key:"total_ghz", label:"TOTAL", color:"#22d3ee"}];
      const chartHover = {};
      function finite(value) { const n = Number(value); return Number.isFinite(n) ? n : null; }
      function ghzFromKhz(value) { const n = finite(value); return n === null ? null : n / 1000000; }
      function fmt(value, suffix, digits) { const n = finite(value); return n === null ? "-" : n.toFixed(digits) + suffix; }
      function latestValue(history, key) { for (let i = history.length - 1; i >= 0; i -= 1) { const value = finite(history[i][key]); if (value !== null) return value; } return null; }
      function updateLegend(id, series, history, suffix, digits) {
        const el = document.getElementById(id);
        if (!el) return;
        el.replaceChildren();
        series.forEach(item => {
          const span = document.createElement("span");
          span.className = "chart-key";
          span.style.setProperty("--key-color", item.color);
          span.textContent = item.label + " " + fmt(latestValue(history, item.key), suffix, digits);
          el.appendChild(span);
        });
      }
      function resizeCanvas(canvas) {
        const rect = canvas.getBoundingClientRect();
        const dpr = window.devicePixelRatio || 1;
        const width = Math.max(320, Math.floor(rect.width));
        const height = Math.max(180, Math.floor(rect.height || 220));
        if (canvas.width !== Math.floor(width * dpr) || canvas.height !== Math.floor(height * dpr)) {
          canvas.width = Math.floor(width * dpr);
          canvas.height = Math.floor(height * dpr);
        }
        const ctx = canvas.getContext("2d");
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        return {ctx, width, height};
      }
      function bindChartHover(canvas) {
        if (canvas.dataset.hoverBound === "true") return;
        canvas.dataset.hoverBound = "true";
        canvas.addEventListener("mousemove", event => {
          const rect = canvas.getBoundingClientRect();
          chartHover[canvas.id] = {
            x: event.clientX - rect.left,
            y: event.clientY - rect.top
          };
          drawHardwareCharts();
        });
        canvas.addEventListener("mouseleave", () => {
          delete chartHover[canvas.id];
          drawHardwareCharts();
        });
      }
      function chartPalette() {
        const isLight = (document.body.dataset.theme || "").startsWith("light");
        return {
          background: isLight ? "#f8fafc" : "#07101a",
          grid: isLight ? "rgba(100,116,139,.22)" : "rgba(148,163,184,.18)",
          axis: isLight ? "#64748b" : "#91a0b4",
          tooltipBackground: isLight ? "rgba(255,255,255,.96)" : "rgba(2,6,23,.94)",
          tooltipBorder: isLight ? "rgba(100,116,139,.34)" : "rgba(148,163,184,.42)",
          tooltipText: isLight ? "#475569" : "#91a0b4",
          nodeBackground: isLight ? "#ffffff" : "#020617"
        };
      }
      function drawChartTooltip(ctx, width, height, pad, target, options) {
        const palette = chartPalette();
        const timestamp = target.time ? new Date(target.time) : null;
        const timeText = timestamp && !Number.isNaN(timestamp.getTime())
          ? timestamp.toLocaleTimeString([], {hour:"2-digit", minute:"2-digit", second:"2-digit"})
          : "";
        const valueText = target.series.label + " " + fmt(target.value, " " + options.unit, options.tooltipDigits);
        const lines = timeText ? [valueText, timeText] : [valueText];
        ctx.save();
        ctx.strokeStyle = "rgba(226,232,240,.42)";
        ctx.lineWidth = 1;
        ctx.setLineDash([4, 4]);
        ctx.beginPath();
        ctx.moveTo(target.x, pad.top);
        ctx.lineTo(target.x, height - pad.bottom);
        ctx.stroke();
        ctx.setLineDash([]);
        ctx.fillStyle = palette.nodeBackground;
        ctx.strokeStyle = target.series.color;
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.arc(target.x, target.y, 5, 0, Math.PI * 2);
        ctx.fill();
        ctx.stroke();
        ctx.font = "12px Inter, system-ui, sans-serif";
        const tooltipW = Math.max(...lines.map(line => ctx.measureText(line).width)) + 18;
        const tooltipH = lines.length * 17 + 12;
        let x = target.x + 12;
        let y = target.y - tooltipH - 12;
        if (x + tooltipW > width - 8) x = target.x - tooltipW - 12;
        if (y < 8) y = target.y + 12;
        if (y + tooltipH > height - 8) y = height - tooltipH - 8;
        ctx.fillStyle = palette.tooltipBackground;
        ctx.strokeStyle = palette.tooltipBorder;
        ctx.lineWidth = 1;
        ctx.beginPath();
        if (ctx.roundRect) ctx.roundRect(x, y, tooltipW, tooltipH, 6);
        else ctx.rect(x, y, tooltipW, tooltipH);
        ctx.fill();
        ctx.stroke();
        ctx.fillStyle = target.series.color;
        ctx.font = "700 12px Inter, system-ui, sans-serif";
        ctx.fillText(lines[0], x + 9, y + 18);
        if (lines[1]) {
          ctx.fillStyle = palette.tooltipText;
          ctx.font = "11px Inter, system-ui, sans-serif";
          ctx.fillText(lines[1], x + 9, y + 35);
        }
        ctx.restore();
      }
      function drawChart(canvasId, history, series, options) {
        const canvas = document.getElementById(canvasId);
        if (!canvas) return;
        bindChartHover(canvas);
        const chart = resizeCanvas(canvas);
        const ctx = chart.ctx;
        const width = chart.width;
        const height = chart.height;
        const palette = chartPalette();
        const pad = {left:46, right:14, top:14, bottom:28};
        const plotW = width - pad.left - pad.right;
        const plotH = height - pad.top - pad.bottom;
        ctx.clearRect(0, 0, width, height);
        ctx.fillStyle = palette.background;
        ctx.fillRect(0, 0, width, height);
        const values = [];
        history.forEach(point => series.forEach(item => { const value = finite(point[item.key]); if (value !== null) values.push(value); }));
        if (!values.length) {
          ctx.fillStyle = palette.axis;
          ctx.font = "13px Inter, system-ui, sans-serif";
          ctx.fillText(options.emptyText, pad.left, height / 2);
          return;
        }
        let min = Math.min(...values);
        let max = Math.max(...values);
        const margin = Math.max((max - min) * 0.12, options.minMargin);
        min = Math.floor((min - margin) / options.step) * options.step;
        max = Math.ceil((max + margin) / options.step) * options.step;
        if (options.minValue !== undefined) min = Math.max(options.minValue, min);
        if (min === max) max = min + options.step;
        ctx.strokeStyle = palette.grid;
        ctx.lineWidth = 1;
        ctx.fillStyle = palette.axis;
        ctx.font = "11px Inter, system-ui, sans-serif";
        for (let i = 0; i <= 4; i += 1) {
          const y = pad.top + (plotH * i / 4);
          const value = max - ((max - min) * i / 4);
          ctx.beginPath();
          ctx.moveTo(pad.left, y);
          ctx.lineTo(width - pad.right, y);
          ctx.stroke();
          ctx.fillText(value.toFixed(options.axisDigits), 8, y + 4);
        }
        const xFor = index => pad.left + (history.length <= 1 ? plotW : plotW * index / (history.length - 1));
        const yFor = value => pad.top + plotH - ((value - min) / (max - min)) * plotH;
        const points = [];
        series.forEach(item => {
          ctx.strokeStyle = item.color;
          ctx.lineWidth = 2;
          ctx.beginPath();
          let started = false;
          history.forEach((point, index) => {
            const value = finite(point[item.key]);
            if (value === null) { started = false; return; }
            const x = xFor(index);
            const y = yFor(value);
            points.push({x, y, value, time: point.time, series: item});
            if (!started) { ctx.moveTo(x, y); started = true; } else { ctx.lineTo(x, y); }
          });
          ctx.stroke();
          const current = latestValue(history, item.key);
          if (current !== null) {
            ctx.fillStyle = item.color;
            ctx.beginPath();
            ctx.arc(xFor(history.length - 1), yFor(current), 3, 0, Math.PI * 2);
            ctx.fill();
          }
        });
        ctx.fillStyle = palette.axis;
        ctx.fillText(options.unit, width - pad.right - 28, height - 8);
        const hover = chartHover[canvasId];
        if (hover && points.length) {
          let nearest = null;
          points.forEach(point => {
            const distance = Math.hypot(point.x - hover.x, point.y - hover.y);
            if (!nearest || distance < nearest.distance) nearest = {...point, distance};
          });
          if (nearest && nearest.distance <= 18) drawChartTooltip(ctx, width, height, pad, nearest, options);
        }
      }
      function drawHardwareCharts() {
        drawChart("temperature-chart", metricHistory.temperature, temperatureSeries, {unit:"C", step:5, minMargin:2, axisDigits:0, tooltipDigits:1, emptyText: lang === "zh" ? "等待硬體溫度資料" : "Waiting for hardware temperature"});
        drawChart("freq-chart", metricHistory.freq, freqSeries, {unit:"GHz", step:.5, minMargin:.2, axisDigits:1, tooltipDigits:2, minValue:0, emptyText: lang === "zh" ? "等待總頻率資料" : "Waiting for total frequency"});
      }
      async function refreshHardwareMetrics() {
        try {
          const res = await fetch("/api/system/hardware-metrics", {cache:"no-store"});
          if (!res.ok) throw new Error(lang === "zh" ? "硬體指標無法讀取" : "Hardware metrics unavailable");
          const data = await res.json();
          const summary = (((data.temperature || {}).summary) || {});
          const tempPoint = {time: Date.now()};
          temperatureSeries.forEach(item => { const source = summary[item.key] || {}; tempPoint[item.key] = finite(source.temp_c); });
          metricHistory.temperature.push(tempPoint);
          const cores = (((data.cpu_freq || {}).cores) || []);
          let totalKhz = finite((data.cpu_freq || {}).total_cur_khz);
          if (totalKhz === null) totalKhz = cores.reduce((sum, core) => sum + (finite(core.cur_khz) || 0), 0);
          metricHistory.freq.push({time: Date.now(), total_ghz: ghzFromKhz(totalKhz)});
          metricHistory.temperature.splice(0, Math.max(0, metricHistory.temperature.length - maxMetricPoints));
          metricHistory.freq.splice(0, Math.max(0, metricHistory.freq.length - maxMetricPoints));
          updateLegend("temperature-legend", temperatureSeries, metricHistory.temperature, " C", 1);
          updateLegend("freq-legend", freqSeries, metricHistory.freq, " GHz", 2);
          const temperatureCurrent = temperatureSeries.map(item => item.label + " " + fmt(latestValue(metricHistory.temperature, item.key), " C", 1)).join(" / ");
          const freqCurrent = "TOTAL " + fmt(latestValue(metricHistory.freq, "total_ghz"), " GHz", 2);
          const temperatureEl = document.getElementById("temperature-current");
          const freqEl = document.getElementById("freq-current");
          if (temperatureEl) temperatureEl.textContent = temperatureCurrent;
          if (freqEl) freqEl.textContent = freqCurrent;
          drawHardwareCharts();
        } catch (err) {
          const message = err.message || (lang === "zh" ? "硬體指標無法讀取" : "Hardware metrics unavailable");
          const temperatureEl = document.getElementById("temperature-current");
          const freqEl = document.getElementById("freq-current");
          if (temperatureEl) temperatureEl.textContent = message;
          if (freqEl) freqEl.textContent = message;
        }
      }
      applyLang();
      refreshHardwareMetrics();
      window.setInterval(refreshHardwareMetrics, 5000);
      window.addEventListener("resize", drawHardwareCharts);
    })();

(function () {
  const links = Array.from(document.querySelectorAll('.nav-link[href^="#"]'));
  const sections = links
    .map(link => ({link, target: document.querySelector(link.getAttribute('href'))}))
    .filter(item => item.target);
  if (!sections.length) return;

  function setActiveNav() {
    const probe = window.scrollY + 120;
    let active = sections[0];
    sections.forEach(item => {
      if (item.target.offsetTop <= probe) active = item;
    });
    sections.forEach(item => {
      if (item.link.hidden || item.link.getAttribute('aria-hidden') === 'true') {
        item.link.classList.remove('active');
        item.link.removeAttribute('aria-current');
        return;
      }
      const isActive = item === active;
      item.link.classList.toggle('active', isActive);
      if (isActive) item.link.setAttribute('aria-current', 'true');
      else item.link.removeAttribute('aria-current');
    });
  }

  links.forEach(link => {
    link.addEventListener('click', () => {
      window.setTimeout(setActiveNav, 80);
    });
  });
  window.addEventListener('scroll', setActiveNav, {passive: true});
  window.addEventListener('resize', setActiveNav);
  setActiveNav();
})();
