const eventsBody = document.getElementById('events-body');
    const eventsState = document.getElementById('events-state');
    const deleteSelected = document.getElementById('delete-selected');
    const selectAll = document.getElementById('select-all');
    const dialog = document.getElementById('snapshot-dialog');
    const modalImg = document.getElementById('modal-img');
    let offset = 0;
    let total = 0;
    let currentEvents = [];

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
      button.textContent = busy ? (text || '處理中...') : button.dataset.originalText;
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
      target.innerHTML = (rows || []).map(row => `<div class="summary-row"><strong>${escapeHtml(row[nameKey] || 'unknown')}</strong><span>${Number(row.count || 0)}</span></div>`).join('') || '<div class="state">尚無資料。</div>';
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
        eventsBody.innerHTML = '<tr class="empty-row"><td colspan="9">沒有符合條件的事件。</td></tr>';
        syncSelectionState();
        return;
      }
      eventsBody.innerHTML = currentEvents.map(event => {
        const conf = event.confidence == null ? '-' : Number(event.confidence).toFixed(2);
        const box = [event.x, event.y, event.width, event.height].every(value => value != null) ? `${event.x}, ${event.y}, ${event.width}x${event.height}` : '-';
        const snapshotSrc = event.snapshot_path ? `/${event.snapshot_path}` : '';
        const snap = snapshotSrc ? `<button class="snapshot-button" type="button" data-src="${escapeHtml(snapshotSrc)}"><img class="snapshot" src="${escapeHtml(snapshotSrc)}" alt="事件截圖"></button>` : '-';
        const raw = event.raw_metadata ? escapeHtml(event.raw_metadata) : '-';
        return `<tr><td><input type="checkbox" data-event-id="${event.id}" aria-label="選取事件 ${event.id}"></td><td class="mono">${event.id}</td><td class="mono">${escapeHtml(event.created_at || '')}</td><td>${escapeHtml(event.mode_id || '-')}</td><td>${escapeHtml(event.class_name || '-')}</td><td>${conf}</td><td class="mono">${escapeHtml(box)}</td><td>${snap}</td><td class="raw-cell" title="${raw}">${raw}</td></tr>`;
      }).join('');
      syncSelectionState();
    }

    function updatePager(limit) {
      const page = Math.floor(offset / limit) + 1;
      const pages = Math.max(1, Math.ceil(total / limit));
      document.getElementById('page-state').textContent = `第 ${page} / ${pages} 頁`;
      document.getElementById('prev-page').disabled = offset <= 0;
      document.getElementById('next-page').disabled = offset + limit >= total;
      document.getElementById('events-range').textContent = `顯示 ${total ? offset + 1 : 0}-${Math.min(offset + limit, total)} / ${total}`;
    }

    async function loadEvents() {
      eventsState.className = 'state';
      eventsState.textContent = '正在載入事件...';
      const params = queryParams();
      const limit = Number(params.get('limit'));
      try {
        const response = await fetch('/api/events/manage?' + params.toString(), {cache: 'no-store'});
        const data = await response.json();
        if (!response.ok || data.ok === false) throw new Error(data.error || '事件載入失敗');
        total = Number(data.total || 0);
        renderMetrics(data);
        renderEvents(data.events || []);
        updatePager(limit);
        eventsState.className = 'state ok';
        eventsState.textContent = '事件已更新。';
      } catch (error) {
        eventsState.className = 'state error';
        eventsState.textContent = error.message || '事件載入失敗';
      }
    }

    async function postJson(url, payload) {
      const response = await fetch(url, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload), cache: 'no-store'});
      const data = await response.json().catch(() => ({ok:false,error:'伺服器回應不是有效 JSON'}));
      if (!response.ok || data.ok === false) throw new Error(data.error || '請求失敗');
      return data;
    }

    async function deleteSelectedEvents() {
      const ids = selectedIds();
      if (!ids.length) return;
      if (!window.confirm(`確定刪除 ${ids.length} 筆事件？`)) return;
      setBusy(deleteSelected, true);
      try {
        const data = await postJson('/api/events/delete', {ids, delete_snapshots: document.getElementById('delete-snapshots').checked});
        document.getElementById('cleanup-state').className = 'state ok';
        document.getElementById('cleanup-state').textContent = `已刪除 ${data.deleted || 0} 筆事件，${data.snapshots?.deleted_files || 0} 個截圖檔。`;
        await loadEvents();
      } catch (error) {
        window.alert(error.message || '刪除失敗');
      } finally {
        setBusy(deleteSelected, false);
      }
    }

    async function cleanupOldEvents() {
      const days = Number(document.getElementById('cleanup-days').value || 30);
      if (!window.confirm(`確定清理早於 ${days} 天的事件？`)) return;
      const button = document.getElementById('cleanup-old');
      const state = document.getElementById('cleanup-state');
      setBusy(button, true);
      try {
        const data = await postJson('/api/events/cleanup', {older_than_days: days, delete_snapshots: document.getElementById('cleanup-snapshots').checked});
        state.className = 'state ok';
        state.textContent = `已清理 ${data.deleted || 0} 筆事件，${data.snapshots?.deleted_files || 0} 個截圖檔。`;
        offset = 0;
        await loadEvents();
      } catch (error) {
        state.className = 'state error';
        state.textContent = error.message || '清理失敗';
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
    loadEvents();
