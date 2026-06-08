const eventsBody = document.getElementById('events-body');
    const eventsState = document.getElementById('events-state');
    const deleteSelected = document.getElementById('delete-selected');
    const selectAll = document.getElementById('select-all');
    const dialog = document.getElementById('snapshot-dialog');
    const modalImg = document.getElementById('modal-img');
    let offset = 0;
    let total = 0;
    let currentEvents = [];
    let lang = localStorage.getItem('lang') || 'zh';
    const i18n = {
      zh: {
        pageTitle: '事件與截圖管理 | RTSP AI Dashboard',
        pageHeading: '事件與截圖管理',
        pageSubtitle: '篩選、檢視與清理 detection events 和 snapshot 檔案。',
        running: '運行中',
        stopped: '已停止',
        modelSettings: '模型設定',
        backDashboard: '回到儀表板',
        metricTotal: '事件總數',
        metricTotalHelp: '目前資料庫事件',
        metricSnapshots: '有截圖事件',
        metricSnapshotsHelp: 'snapshot_path 不為空',
        metricFiles: 'Snapshot 檔案',
        metricLast: '最後事件',
        filtersTitle: '篩選',
        filtersSubtitle: '使用現有 detection_events 欄位篩選，不修改模型或 pipeline 邏輯。',
        refresh: '重新整理',
        reset: '重設',
        all: '全部',
        withSnapshot: '有截圖',
        withoutSnapshot: '無截圖',
        pageSize: '每頁',
        eventsTitle: '事件列表',
        notLoaded: '尚未載入。',
        deleteSnapshots: '同步刪除截圖檔',
        deleteSelected: '刪除選取',
        loadingEvents: '正在載入事件...',
        selectPage: '全選目前頁面',
        time: '時間',
        position: '位置',
        snapshot: '截圖',
        prevPage: '上一頁',
        nextPage: '下一頁',
        classSummary: '類別摘要',
        classSummaryHelp: '依 class_name 統計前 20 筆。',
        modeSummary: 'Mode 摘要',
        modeSummaryHelp: '依 mode_id 統計。',
        retentionCleanup: '保留清理',
        retentionHelp: '刪除早於指定天數的事件，可同步移除 snapshot 檔。',
        retentionDays: '保留天數',
        cleanupOld: '清理舊事件',
        cleanupIdle: '尚未執行清理。',
        close: '關閉',
        snapshotPreview: '事件截圖預覽',
        processing: '處理中...',
        noData: '尚無資料。',
        noMatchingEvents: '沒有符合條件的事件。',
        eventSnapshotAlt: '事件截圖',
        selectEvent: id => `選取事件 ${id}`,
        pageState: (page, pages) => `第 ${page} / ${pages} 頁`,
        range: (from, to, totalValue) => `顯示 ${from}-${to} / ${totalValue}`,
        loadingState: '正在載入事件...',
        loadFailed: '事件載入失敗',
        updated: '事件已更新。',
        invalidJson: '伺服器回應不是有效 JSON',
        requestFailed: '請求失敗',
        confirmDelete: count => `確定刪除 ${count} 筆事件？`,
        deleted: (events, files) => `已刪除 ${events} 筆事件，${files} 個截圖檔。`,
        deleteFailed: '刪除失敗',
        confirmCleanup: days => `確定清理早於 ${days} 天的事件？`,
        cleaned: (events, files) => `已清理 ${events} 筆事件，${files} 個截圖檔。`,
        cleanupFailed: '清理失敗'
      },
      en: {
        pageTitle: 'Event and Snapshot Management | RTSP AI Dashboard',
        pageHeading: 'Event and Snapshot Management',
        pageSubtitle: 'Filter, inspect, and clean up detection events and snapshot files.',
        running: 'RUNNING',
        stopped: 'STOPPED',
        modelSettings: 'Model Settings',
        backDashboard: 'Back to Dashboard',
        metricTotal: 'Total Events',
        metricTotalHelp: 'Current database events',
        metricSnapshots: 'Events With Snapshots',
        metricSnapshotsHelp: 'snapshot_path is present',
        metricFiles: 'Snapshot Files',
        metricLast: 'Last Event',
        filtersTitle: 'Filters',
        filtersSubtitle: 'Filter existing detection_events fields without changing model or pipeline logic.',
        refresh: 'Refresh',
        reset: 'Reset',
        all: 'All',
        withSnapshot: 'With snapshot',
        withoutSnapshot: 'Without snapshot',
        pageSize: 'Page size',
        eventsTitle: 'Event List',
        notLoaded: 'Not loaded yet.',
        deleteSnapshots: 'Delete snapshot files too',
        deleteSelected: 'Delete Selected',
        loadingEvents: 'Loading events...',
        selectPage: 'Select current page',
        time: 'Time',
        position: 'Box',
        snapshot: 'Snapshot',
        prevPage: 'Previous',
        nextPage: 'Next',
        classSummary: 'Class Summary',
        classSummaryHelp: 'Top 20 counts by class_name.',
        modeSummary: 'Mode Summary',
        modeSummaryHelp: 'Counts by mode_id.',
        retentionCleanup: 'Retention Cleanup',
        retentionHelp: 'Delete events older than the selected number of days and optionally remove snapshot files.',
        retentionDays: 'Retention days',
        cleanupOld: 'Clean Old Events',
        cleanupIdle: 'Cleanup has not run yet.',
        close: 'Close',
        snapshotPreview: 'Event snapshot preview',
        processing: 'Processing...',
        noData: 'No data yet.',
        noMatchingEvents: 'No matching events.',
        eventSnapshotAlt: 'Event snapshot',
        selectEvent: id => `Select event ${id}`,
        pageState: (page, pages) => `Page ${page} / ${pages}`,
        range: (from, to, totalValue) => `Showing ${from}-${to} / ${totalValue}`,
        loadingState: 'Loading events...',
        loadFailed: 'Event load failed',
        updated: 'Events updated.',
        invalidJson: 'Server response was not valid JSON',
        requestFailed: 'Request failed',
        confirmDelete: count => `Delete ${count} selected event(s)?`,
        deleted: (events, files) => `Deleted ${events} event(s) and ${files} snapshot file(s).`,
        deleteFailed: 'Delete failed',
        confirmCleanup: days => `Clean events older than ${days} day(s)?`,
        cleaned: (events, files) => `Cleaned ${events} event(s) and ${files} snapshot file(s).`,
        cleanupFailed: 'Cleanup failed'
      }
    };

    function t(key, ...args) {
      const value = (i18n[lang] && i18n[lang][key]) || i18n.zh[key] || key;
      return typeof value === 'function' ? value(...args) : value;
    }

    function applyLang() {
      document.documentElement.lang = lang === 'zh' ? 'zh-Hant' : 'en';
      document.title = t('pageTitle');
      const langButton = document.getElementById('lang-btn');
      if (langButton) langButton.textContent = lang === 'zh' ? 'EN' : '中';
      document.querySelectorAll('[data-i18n]').forEach(element => {
        element.textContent = t(element.dataset.i18n);
      });
      document.querySelectorAll('[data-i18n-attr]').forEach(element => {
        element.dataset.i18nAttr.split(',').forEach(pair => {
          const [attr, key] = pair.split(':').map(part => part.trim());
          if (attr && key) element.setAttribute(attr, t(key));
        });
      });
      const runState = document.getElementById('run-state');
      if (runState) runState.textContent = t(runState.dataset.state || 'stopped');
      updatePager(Number(document.getElementById('page-size').value || 50));
    }

    function formatBytes(bytes) {
      const value = Number(bytes || 0);
      if (value < 1024) return value + ' B';
      if (value < 1024 * 1024) return (value / 1024).toFixed(1) + ' KB';
      if (value < 1024 * 1024 * 1024) return (value / 1024 / 1024).toFixed(1) + ' MB';
      return (value / 1024 / 1024 / 1024).toFixed(1) + ' GB';
    }

    function escapeHtml(value) {
      return String(value == null ? '' : value).replace(/[&<>'"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[c]));
    }

    function setBusy(button, busy, text) {
      if (!button.dataset.originalText) button.dataset.originalText = button.textContent;
      button.disabled = busy;
      button.setAttribute('aria-busy', busy ? 'true' : 'false');
      button.textContent = busy ? (text || t('processing')) : button.dataset.originalText;
    }

    function selectedIds() {
      return Array.from(eventsBody.querySelectorAll('input[data-event-id]:checked')).map(input => Number(input.dataset.eventId));
    }

    function syncSelectionState() {
      const ids = selectedIds();
      deleteSelected.disabled = ids.length === 0;
      const boxes = Array.from(eventsBody.querySelectorAll('input[data-event-id]'));
      selectAll.checked = boxes.length > 0 && boxes.every(input => input.checked);
      selectAll.indeterminate = boxes.some(input => input.checked) && !selectAll.checked;
    }

    function queryParams() {
      const limit = Number(document.getElementById('page-size').value || 50);
      const params = new URLSearchParams({limit, offset});
      const values = {
        mode: document.getElementById('filter-mode').value,
        class: document.getElementById('filter-class').value.trim(),
        snapshot: document.getElementById('filter-snapshot').value,
        from: document.getElementById('filter-from').value,
        to: document.getElementById('filter-to').value
      };
      Object.entries(values).forEach(([key, value]) => { if (value) params.set(key, value); });
      return params;
    }

    function renderSummaryList(targetId, rows, nameKey) {
      const target = document.getElementById(targetId);
      target.innerHTML = (rows || []).map(row => `<div class="summary-row"><strong>${escapeHtml(row[nameKey] || 'unknown')}</strong><span>${Number(row.count || 0)}</span></div>`).join('') || `<div class="state">${escapeHtml(t('noData'))}</div>`;
    }

    function renderMetrics(data) {
      const summary = data.summary || {};
      const storage = data.snapshot_storage || {};
      document.getElementById('metric-total').textContent = summary.total || 0;
      document.getElementById('metric-snapshots').textContent = summary.with_snapshots || 0;
      document.getElementById('metric-files').textContent = storage.files || 0;
      document.getElementById('metric-bytes').textContent = formatBytes(storage.bytes || 0);
      document.getElementById('metric-last').textContent = summary.last_event || '-';
      renderSummaryList('class-summary', summary.classes, 'class_name');
      renderSummaryList('mode-summary', summary.modes, 'mode_id');
    }

    function renderEvents(events) {
      currentEvents = events || [];
      if (!currentEvents.length) {
        eventsBody.innerHTML = `<tr class="empty-row"><td colspan="9">${escapeHtml(t('noMatchingEvents'))}</td></tr>`;
        syncSelectionState();
        return;
      }
      eventsBody.innerHTML = currentEvents.map(event => {
        const conf = event.confidence == null ? '-' : Number(event.confidence).toFixed(2);
        const box = [event.x, event.y, event.width, event.height].every(value => value != null) ? `${event.x}, ${event.y}, ${event.width}x${event.height}` : '-';
        const snapshotSrc = event.snapshot_path ? `/${event.snapshot_path}` : '';
        const snap = snapshotSrc ? `<button class="snapshot-button" type="button" data-src="${escapeHtml(snapshotSrc)}"><img class="snapshot" src="${escapeHtml(snapshotSrc)}" alt="${escapeHtml(t('eventSnapshotAlt'))}"></button>` : '-';
        const raw = event.raw_metadata ? escapeHtml(event.raw_metadata) : '-';
        return `<tr><td><input type="checkbox" data-event-id="${event.id}" aria-label="${escapeHtml(t('selectEvent', event.id))}"></td><td class="mono">${event.id}</td><td class="mono">${escapeHtml(event.created_at || '')}</td><td>${escapeHtml(event.mode_id || '-')}</td><td>${escapeHtml(event.class_name || '-')}</td><td>${conf}</td><td class="mono">${escapeHtml(box)}</td><td>${snap}</td><td class="raw-cell" title="${raw}">${raw}</td></tr>`;
      }).join('');
      syncSelectionState();
    }

    function updatePager(limit) {
      const page = Math.floor(offset / limit) + 1;
      const pages = Math.max(1, Math.ceil(total / limit));
      document.getElementById('page-state').textContent = t('pageState', page, pages);
      document.getElementById('prev-page').disabled = offset <= 0;
      document.getElementById('next-page').disabled = offset + limit >= total;
      document.getElementById('events-range').textContent = t('range', total ? offset + 1 : 0, Math.min(offset + limit, total), total);
    }

    async function loadEvents() {
      eventsState.className = 'state';
      eventsState.textContent = t('loadingState');
      const params = queryParams();
      const limit = Number(params.get('limit'));
      try {
        const response = await fetch('/api/events/manage?' + params.toString(), {cache: 'no-store'});
        const data = await response.json();
        if (!response.ok || data.ok === false) throw new Error(data.error || t('loadFailed'));
        total = Number(data.total || 0);
        renderMetrics(data);
        renderEvents(data.events || []);
        updatePager(limit);
        eventsState.className = 'state ok';
        eventsState.textContent = t('updated');
      } catch (error) {
        eventsState.className = 'state error';
        eventsState.textContent = error.message || t('loadFailed');
      }
    }

    async function postJson(url, payload) {
      const response = await fetch(url, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload), cache: 'no-store'});
      const data = await response.json().catch(() => ({ok:false,error:t('invalidJson')}));
      if (!response.ok || data.ok === false) throw new Error(data.error || t('requestFailed'));
      return data;
    }

    async function deleteSelectedEvents() {
      const ids = selectedIds();
      if (!ids.length) return;
      if (!window.confirm(t('confirmDelete', ids.length))) return;
      setBusy(deleteSelected, true);
      try {
        const data = await postJson('/api/events/delete', {ids, delete_snapshots: document.getElementById('delete-snapshots').checked});
        document.getElementById('cleanup-state').className = 'state ok';
        document.getElementById('cleanup-state').textContent = t('deleted', data.deleted || 0, data.snapshots?.deleted_files || 0);
        await loadEvents();
      } catch (error) {
        window.alert(error.message || t('deleteFailed'));
      } finally {
        setBusy(deleteSelected, false);
      }
    }

    async function cleanupOldEvents() {
      const days = Number(document.getElementById('cleanup-days').value || 30);
      if (!window.confirm(t('confirmCleanup', days))) return;
      const button = document.getElementById('cleanup-old');
      const state = document.getElementById('cleanup-state');
      setBusy(button, true);
      try {
        const data = await postJson('/api/events/cleanup', {older_than_days: days, delete_snapshots: document.getElementById('cleanup-snapshots').checked});
        state.className = 'state ok';
        state.textContent = t('cleaned', data.deleted || 0, data.snapshots?.deleted_files || 0);
        offset = 0;
        await loadEvents();
      } catch (error) {
        state.className = 'state error';
        state.textContent = error.message || t('cleanupFailed');
      } finally {
        setBusy(button, false);
      }
    }

    document.getElementById('refresh-events').addEventListener('click', loadEvents);
    document.getElementById('reset-filters').addEventListener('click', () => {
      ['filter-mode','filter-class','filter-from','filter-to'].forEach(id => { document.getElementById(id).value = ''; });
      document.getElementById('filter-snapshot').value = 'all';
      offset = 0;
      loadEvents();
    });
    ['filter-mode','filter-snapshot','filter-from','filter-to','page-size'].forEach(id => document.getElementById(id).addEventListener('change', () => { offset = 0; loadEvents(); }));
    document.getElementById('filter-class').addEventListener('input', () => { window.clearTimeout(loadEvents.classTimer); loadEvents.classTimer = window.setTimeout(() => { offset = 0; loadEvents(); }, 350); });
    document.getElementById('prev-page').addEventListener('click', () => { const limit = Number(document.getElementById('page-size').value || 50); offset = Math.max(0, offset - limit); loadEvents(); });
    document.getElementById('next-page').addEventListener('click', () => { const limit = Number(document.getElementById('page-size').value || 50); offset += limit; loadEvents(); });
    selectAll.addEventListener('change', () => { eventsBody.querySelectorAll('input[data-event-id]').forEach(input => { input.checked = selectAll.checked; }); syncSelectionState(); });
    eventsBody.addEventListener('change', event => { if (event.target.matches('input[data-event-id]')) syncSelectionState(); });
    eventsBody.addEventListener('click', event => {
      const button = event.target.closest('.snapshot-button');
      if (!button) return;
      modalImg.src = button.dataset.src;
      dialog.showModal();
    });
    document.getElementById('close-dialog').addEventListener('click', () => { dialog.close(); modalImg.removeAttribute('src'); });
    deleteSelected.addEventListener('click', deleteSelectedEvents);
    document.getElementById('cleanup-old').addEventListener('click', cleanupOldEvents);
    document.getElementById('lang-btn').addEventListener('click', () => {
      lang = lang === 'zh' ? 'en' : 'zh';
      localStorage.setItem('lang', lang);
      applyLang();
      renderEvents(currentEvents);
    });
    applyLang();
    loadEvents();
