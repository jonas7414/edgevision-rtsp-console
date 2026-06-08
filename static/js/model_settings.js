const editor = document.getElementById('config-editor');
    const checkFiles = document.getElementById('check-files');
    const lineGutter = document.getElementById('line-gutter');
    const validationState = document.getElementById('validation-state');
    const validationDetail = document.getElementById('validation-detail');
    const fileRoot = document.getElementById('file-root');
    const filePath = document.getElementById('file-path');
    const fileList = document.getElementById('file-list');
    const fileUp = document.getElementById('file-up');
    const selectedFile = document.getElementById('selected-file');
    const copySelected = document.getElementById('copy-selected');
    const uploadInput = document.getElementById('file-upload-input');
    const uploadFile = document.getElementById('upload-file');
    const downloadProvider = document.getElementById('download-provider');
    const downloadUrl = document.getElementById('download-url');
    const downloadName = document.getElementById('download-name');
    const downloadFile = document.getElementById('download-file');
    const downloadFileHf = document.getElementById('download-file-hf');
    const hfRepoId = document.getElementById('hf-repo-id');
    const hfFilePath = document.getElementById('hf-file-path');
    const hfRevision = document.getElementById('hf-revision');
    const hfToken = document.getElementById('hf-token');
    const deleteSelected = document.getElementById('delete-selected');
    const fileOverwrite = document.getElementById('file-overwrite');
    const snapshotInterval = document.getElementById('snapshot-interval');
    const modeSnapshotList = document.getElementById('mode-snapshot-list');
    const writeSnapshotSettings = document.getElementById('write-snapshot-settings');
    const versionState = document.getElementById('version-state');
    const versionList = document.getElementById('version-list');
    let selectedAbsolutePath = '';
    let selectedRelativePath = '';
    let currentParent = null;
    let latestSummary = null;
    let lang = localStorage.getItem('lang') || 'zh';
    const i18n = {
      zh: {
        pageTitle: '模型設定 | RTSP AI Dashboard',
        pageHeading: '模型設定',
        pageSubtitle: '線上調整 config.json、驗證設定，並套用到目前 Runtime。',
        running: '運行中',
        stopped: '已停止',
        eventManager: '事件管理',
        backDashboard: '回到儀表板',
        snapshotSettings: '截圖設定',
        snapshotSettingsHelp: '控制 snapshot 產生頻率與各模式截圖開關，變更會先寫入左側 JSON。',
        snapshotInterval: '截圖間隔秒數',
        snapshotIntervalHelp: '0 代表不限制；建議至少 10 秒，避免短時間產生太多圖片。',
        modeScreenshots: '各模式 Screen Shot',
        writeJson: '寫入 JSON',
        summarySnapshotInterval: '截圖間隔',
        summarySnapshotModes: '截圖模式',
        processing: '處理中...',
        noValidationOutput: '尚無驗證輸出。',
        allClosed: '全部關閉',
        snapshotJsonError: 'JSON 格式錯誤，無法讀取截圖設定。',
        noModes: '目前 JSON 沒有 modes 設定。',
        snapshotWritten: '截圖設定已寫入 JSON，請驗證後再線上套用。',
        snapshotWriteFailed: '無法寫入截圖設定。',
        invalidJson: '伺服器回應不是有效 JSON',
        requestFailed: '請求失敗',
        requestTimeout: '請求逾時，請確認 Flask API 是否仍在回應。'
      },
      en: {
        pageTitle: 'Model Settings | RTSP AI Dashboard',
        pageHeading: 'Model Settings',
        pageSubtitle: 'Edit config.json online, validate settings, and apply them to the current runtime.',
        running: 'RUNNING',
        stopped: 'STOPPED',
        eventManager: 'Event Manager',
        backDashboard: 'Back to Dashboard',
        snapshotSettings: 'Snapshot Settings',
        snapshotSettingsHelp: 'Control snapshot frequency and per-mode snapshot toggles. Changes are written to the JSON editor first.',
        snapshotInterval: 'Snapshot interval seconds',
        snapshotIntervalHelp: '0 means unlimited. At least 10 seconds is recommended to avoid creating too many images quickly.',
        modeScreenshots: 'Per-mode Screenshots',
        writeJson: 'Write JSON',
        summarySnapshotInterval: 'Snapshot Interval',
        summarySnapshotModes: 'Snapshot Modes',
        processing: 'Processing...',
        noValidationOutput: 'No validation output yet.',
        allClosed: 'All disabled',
        snapshotJsonError: 'Invalid JSON. Snapshot settings cannot be read.',
        noModes: 'The current JSON has no modes setting.',
        snapshotWritten: 'Snapshot settings were written to JSON. Validate before applying online.',
        snapshotWriteFailed: 'Unable to write snapshot settings.',
        invalidJson: 'Server response was not valid JSON',
        requestFailed: 'Request failed',
        requestTimeout: 'Request timed out. Check whether the Flask API is still responding.'
      }
    };

    function t(key) {
      return (i18n[lang] && i18n[lang][key]) || i18n.zh[key] || key;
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
      syncSnapshotControls();
      if (latestSummary) updateSummary(latestSummary);
    }

    function setValidation(kind, message, detail) {
      validationState.className = 'state ' + (kind || '');
      validationState.textContent = message;
      validationDetail.textContent = detail || t('noValidationOutput');
    }

    function renderLineGutter(errorLine = null) {
      const lineCount = Math.max(1, editor.value.split('\n').length);
      const rows = [];
      for (let index = 1; index <= lineCount; index += 1) {
        rows.push(`<div class="line-number ${index === errorLine ? 'error' : ''}">${index}</div>`);
      }
      lineGutter.innerHTML = rows.join('');
      lineGutter.scrollTop = editor.scrollTop;
    }

    function clearErrorMarker() {
      renderLineGutter(null);
    }

    function markErrorLine(detail) {
      renderLineGutter(detail && detail.line ? detail.line : null);
    }

    function setBusy(button, busy) {
      if (!button.dataset.originalText && button.textContent !== t('processing')) {
        button.dataset.originalText = button.textContent;
      }
      button.disabled = busy;
      button.setAttribute('aria-busy', busy ? 'true' : 'false');
      button.textContent = busy ? t('processing') : (button.dataset.originalText || button.textContent);
    }

    function updateSummary(summary) {
      if (!summary) return;
      latestSummary = summary;
      document.getElementById('summary-mode').textContent = summary.active_mode || '-';
      document.getElementById('summary-source').textContent = summary.source_type || '-';
      document.getElementById('summary-module').textContent = summary.module || '-';
      document.getElementById('summary-model').textContent = summary.model_path || '-';
      document.getElementById('summary-labels').textContent = summary.label_path || '-';
      document.getElementById('summary-fps').textContent = summary.preview_fps ? JSON.stringify(summary.preview_fps) : '-';
      document.getElementById('summary-snapshot-interval').textContent = summary.snapshot_interval_seconds == null ? '-' : `${summary.snapshot_interval_seconds}s`;
      if (summary.snapshot_modes) {
        const enabledModes = Object.entries(summary.snapshot_modes).filter(([, enabled]) => enabled).map(([mode]) => mode);
        document.getElementById('summary-snapshot-modes').textContent = enabledModes.length ? enabledModes.join(', ') : t('allClosed');
      }
    }

    function setVersionState(kind, message) {
      versionState.className = 'state ' + (kind || '');
      versionState.textContent = message;
    }

    function renderConfigVersions(versions) {
      versionList.replaceChildren();
      if (!versions.length) {
        setVersionState('', '目前還沒有設定版本。下一次線上套用前會自動建立。');
        return;
      }
      setVersionState('ok', `已載入 ${versions.length} 個設定版本。`);
      versions.forEach(version => {
        const row = document.createElement('div');
        row.className = 'version-row';
        const title = document.createElement('strong');
        title.textContent = version.id || '-';
        const meta = document.createElement('span');
        const summary = version.summary || {};
        meta.textContent = `${version.created_at || '-'} · ${version.reason || 'unknown'} · ${summary.active_mode || '-'} · ${formatBytes(version.size || 0)}`;
        const actions = document.createElement('div');
        actions.className = 'version-actions';
        const loadButton = document.createElement('button');
        loadButton.className = 'btn secondary';
        loadButton.type = 'button';
        loadButton.textContent = '載入檢視';
        loadButton.addEventListener('click', () => loadConfigVersion(version.id, loadButton));
        const rollbackButton = document.createElement('button');
        rollbackButton.className = 'btn danger';
        rollbackButton.type = 'button';
        rollbackButton.textContent = '回滾';
        rollbackButton.addEventListener('click', () => rollbackConfigVersion(version.id, rollbackButton));
        actions.append(loadButton, rollbackButton);
        row.append(title, meta, actions);
        versionList.appendChild(row);
      });
    }

    async function refreshConfigVersions() {
      setVersionState('', '正在載入設定版本...');
      try {
        const response = await fetch('/api/config/versions?limit=20', {cache: 'no-store'});
        const data = await response.json();
        if (!response.ok || data.ok === false) throw new Error(data.error || '無法載入設定版本');
        renderConfigVersions(data.versions || []);
      } catch (error) {
        versionList.replaceChildren();
        setVersionState('error', error.message || '無法載入設定版本');
      }
    }

    async function loadConfigVersion(versionId, button) {
      setBusy(button, true);
      try {
        const response = await fetch(`/api/config/versions/${encodeURIComponent(versionId)}`, {cache: 'no-store'});
        const data = await response.json();
        if (!response.ok || data.ok === false) throw new Error(data.error || '無法載入設定版本');
        editor.value = data.config_text || '';
        renderLineGutter();
        syncSnapshotControls();
        updateSummary(data.summary);
        clearErrorMarker();
        setValidation('', `已載入版本 ${versionId} 到 editor，尚未套用。`, JSON.stringify(data.summary || {}, null, 2));
      } catch (error) {
        setValidation('error', error.message || '無法載入設定版本', '');
      } finally {
        setBusy(button, false);
      }
    }

    async function rollbackConfigVersion(versionId, button) {
      if (!window.confirm(`確定要回滾到這個 config 版本？\n${versionId}`)) return;
      setBusy(button, true);
      try {
        const data = await postJson('/api/config/versions/rollback', {
          version_id: versionId,
          check_files: checkFiles.checked
        }, {timeoutMs: 30000});
        await reloadCurrentConfig();
        renderConfigVersions(data.versions || []);
        setValidation('ok', `已回滾到版本 ${versionId}。`, JSON.stringify(data.summary || {}, null, 2));
      } catch (error) {
        setValidation('error', validationErrorTitle(error), validationErrorDetail(error));
        markErrorLine(error.detail);
        focusEditorLine(error.detail);
      } finally {
        setBusy(button, false);
      }
    }

    function parseEditorConfig() {
      return JSON.parse(editor.value || '{}');
    }

    function writeEditorConfig(config) {
      editor.value = JSON.stringify(config, null, 2) + '\n';
      renderLineGutter();
    }

    function displayModeName(modeId, profile) {
      if (!profile) return modeId;
      return (lang === 'zh' ? (profile.display_name_zh || profile.display_name) : (profile.display_name || profile.display_name_zh)) || modeId;
    }

    function syncSnapshotControls() {
      let config;
      try {
        config = parseEditorConfig();
      } catch (error) {
        modeSnapshotList.innerHTML = `<div class="state error">${t('snapshotJsonError')}</div>`;
        return;
      }
      const interval = Number(config.snapshot_interval_seconds ?? config.event_cooldown_seconds ?? 10);
      snapshotInterval.value = Number.isFinite(interval) ? interval : 10;
      const modes = config.modes && typeof config.modes === 'object' ? config.modes : {};
      modeSnapshotList.replaceChildren();
      Object.entries(modes).forEach(([modeId, profile]) => {
        const row = document.createElement('label');
        row.className = 'mode-snapshot-row';
        const name = document.createElement('span');
        name.textContent = displayModeName(modeId, profile);
        const checkbox = document.createElement('input');
        checkbox.type = 'checkbox';
        checkbox.dataset.modeId = modeId;
        checkbox.checked = profile.enable_snapshot !== false;
        row.append(name, checkbox);
        modeSnapshotList.appendChild(row);
      });
      if (!modeSnapshotList.children.length) {
        modeSnapshotList.innerHTML = `<div class="state">${t('noModes')}</div>`;
      }
    }

    function writeSnapshotControlsToEditor() {
      const config = parseEditorConfig();
      const interval = Number(snapshotInterval.value);
      config.snapshot_interval_seconds = Number.isFinite(interval) ? Math.max(0, interval) : 10;
      if (!config.modes || typeof config.modes !== 'object') config.modes = {};
      modeSnapshotList.querySelectorAll('input[data-mode-id]').forEach(input => {
        const modeId = input.dataset.modeId;
        if (!config.modes[modeId] || typeof config.modes[modeId] !== 'object') config.modes[modeId] = {};
        config.modes[modeId].enable_snapshot = input.checked;
      });
      writeEditorConfig(config);
      clearErrorMarker();
      setValidation('', t('snapshotWritten'), '');
    }

    async function postJson(url, payload, options = {}) {
      const timeoutMs = options.timeoutMs || 10000;
      const controller = new AbortController();
      const timeout = window.setTimeout(() => controller.abort(), timeoutMs);
      try {
        const response = await fetch(url, {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify(payload),
          cache: 'no-store',
          signal: controller.signal
        });
        const data = await response.json().catch(() => ({ok:false,error:t('invalidJson')}));
        if (!response.ok || data.ok === false) {
          const requestError = new Error(data.error || t('requestFailed'));
          requestError.detail = data.error_detail || null;
          throw requestError;
        }
        return data;
      } catch (error) {
        if (error.name === 'AbortError') {
          throw new Error(t('requestTimeout'));
        }
        throw error;
      } finally {
        window.clearTimeout(timeout);
      }
    }

    function setFileOperationState(kind, message, detail) {
      setValidation(kind, message, detail || '');
    }

    function filePayloadBase() {
      return {
        root: fileRoot.value,
        path: filePath.value,
        overwrite: fileOverwrite.checked
      };
    }

    async function uploadSelectedFile() {
      if (!uploadInput.files || !uploadInput.files[0]) {
        setFileOperationState('error', '請先選擇要上傳的檔案。');
        return;
      }
      setBusy(uploadFile, true);
      try {
        const formData = new FormData();
        formData.append('root', fileRoot.value);
        formData.append('path', filePath.value);
        formData.append('overwrite', fileOverwrite.checked ? '1' : '0');
        formData.append('file', uploadInput.files[0]);
        const response = await fetch('/api/files/upload', {method: 'POST', body: formData, cache: 'no-store'});
        const data = await response.json().catch(() => ({ok:false,error:'伺服器回應不是有效 JSON'}));
        if (!response.ok || data.ok === false) throw new Error(data.error || '上傳失敗');
        uploadInput.value = '';
        renderFiles(data);
        setFileOperationState('ok', '檔案已上傳。', data.entry ? data.entry.absolute_path : '');
      } catch (error) {
        setFileOperationState('error', error.message || '上傳失敗');
      } finally {
        setBusy(uploadFile, false);
      }
    }

    function syncDownloadProvider() {
      const provider = downloadProvider.value;
      document.getElementById('download-panel-url').classList.toggle('active', provider === 'url');
      document.getElementById('download-panel-huggingface').classList.toggle('active', provider === 'huggingface');
    }

    async function downloadExternalFile(providerOverride) {
      const provider = providerOverride || downloadProvider.value;
      let button = provider === 'huggingface' ? downloadFileHf : downloadFile;
      let payload = {...filePayloadBase(), provider, filename: downloadName.value.trim()};
      if (provider === 'huggingface') {
        if (!hfRepoId.value.trim() || !hfFilePath.value.trim()) {
          setFileOperationState('error', '請輸入 Hugging Face repo 與檔案路徑。');
          return;
        }
        payload = {
          ...payload,
          repo_id: hfRepoId.value.trim(),
          hf_file: hfFilePath.value.trim(),
          revision: hfRevision.value.trim() || 'main',
          token: hfToken.value.trim()
        };
      } else {
        const url = downloadUrl.value.trim();
        if (!url) {
          setFileOperationState('error', '請輸入下載 URL。');
          return;
        }
        payload.url = url;
      }
      setBusy(button, true);
      try {
        const data = await postJson('/api/files/download', payload, {timeoutMs: 60000});
        renderFiles(data);
        setFileOperationState('ok', provider === 'huggingface' ? '檔案已從 Hugging Face 下載。' : '檔案已從 URL 下載。', data.entry ? data.entry.absolute_path : '');
      } catch (error) {
        setFileOperationState('error', error.message || '下載失敗');
      } finally {
        setBusy(button, false);
      }
    }

    async function deleteCurrentFile() {
      if (!selectedRelativePath) {
        setFileOperationState('error', '請先選取要刪除的檔案。');
        return;
      }
      if (!window.confirm(`確定刪除這個檔案？
${selectedAbsolutePath}`)) return;
      setBusy(deleteSelected, true);
      try {
        const data = await postJson('/api/files/delete', {root: fileRoot.value, path: selectedRelativePath}, {timeoutMs: 10000});
        renderFiles(data);
        setFileOperationState('ok', '檔案已刪除。', selectedAbsolutePath);
      } catch (error) {
        setFileOperationState('error', error.message || '刪除失敗');
      } finally {
        setBusy(deleteSelected, false);
      }
    }

    function validationErrorTitle(error) {
      const detail = error.detail || {};
      if (detail.line) {
        const column = detail.column ? `，第 ${detail.column} 欄` : '';
        return `驗證失敗：第 ${detail.line} 行${column}`;
      }
      return error.message || '驗證失敗';
    }

    function validationErrorDetail(error) {
      const detail = error.detail || {};
      const lines = [];
      if (detail.field) lines.push(`欄位：${detail.field}`);
      if (detail.path) lines.push(`路徑：${detail.path}`);
      if (detail.context) lines.push(`內容：${detail.context}`);
      lines.push(`錯誤：${error.message || detail.message || '驗證失敗'}`);
      return lines.join('\n');
    }

    function focusEditorLine(detail) {
      if (!detail || !detail.line) return;
      const lines = editor.value.split('\n');
      const targetLine = Math.max(1, Math.min(detail.line, lines.length));
      let offset = 0;
      for (let index = 0; index < targetLine - 1; index += 1) {
        offset += lines[index].length + 1;
      }
      offset += Math.max(0, (detail.column || 1) - 1);
      editor.focus({preventScroll: true});
      editor.setSelectionRange(offset, offset);
      editor.scrollIntoView({block: 'center', behavior: 'smooth'});
    }

    async function reloadCurrentConfig() {
      const button = document.getElementById('reload-config');
      setBusy(button, true);
      try {
        const response = await fetch('/api/config/current', {cache:'no-store'});
        const data = await response.json();
        if (!response.ok || data.ok === false) throw new Error(data.error || '無法載入 config');
        editor.value = data.config_text || '';
        updateSummary(data.summary);
        syncSnapshotControls();
        clearErrorMarker();
        setValidation('', '已載入目前 config。', JSON.stringify(data.summary, null, 2));
      } catch (error) {
        setValidation('error', error.message, '');
      } finally {
        setBusy(button, false);
      }
    }

    async function validateConfig(options = {}) {
      const data = await postJson('/api/config/validate', {
        config_text: editor.value,
        check_files: checkFiles.checked,
        include_normalized: false
      }, {timeoutMs: options.timeoutMs || 10000});
      updateSummary(data.summary);
      syncSnapshotControls();
      clearErrorMarker();
      setValidation('ok', 'config.json 驗證通過。', JSON.stringify(data.summary, null, 2));
      return data;
    }

    async function loadFiles(pathOverride) {
      const params = new URLSearchParams({root:fileRoot.value, path:pathOverride ?? filePath.value});
      fileList.innerHTML = '<div class="state">正在載入檔案...</div>';
      try {
        const response = await fetch('/api/files?' + params.toString(), {cache:'no-store'});
        const data = await response.json();
        if (!response.ok || data.ok === false) throw new Error(data.error || '無法列出檔案');
        filePath.value = data.path || '';
        currentParent = data.parent;
        fileUp.disabled = currentParent === null;
        renderFiles(data);
      } catch (error) {
        fileList.innerHTML = '<div class="state error"></div>';
        fileList.firstChild.textContent = error.message;
      }
    }

    function formatShape(shape) {
      return Array.isArray(shape) && shape.length ? '[' + shape.join(', ') + ']' : '-';
    }

    function formatTensor(tensor) {
      if (!tensor) return '-';
      const name = tensor.name ? tensor.name + ' ' : '';
      const quant = tensor.quantized ? ' quantized' : '';
      return `${name}${formatShape(tensor.shape)} ${tensor.type || 'UNKNOWN'}${quant}`;
    }

    function addModelInfoItem(grid, label, value) {
      const item = document.createElement('div');
      item.className = 'model-info-item';
      const small = document.createElement('small');
      small.textContent = label;
      const strong = document.createElement('strong');
      strong.textContent = value == null || value === '' ? '-' : String(value);
      item.append(small, strong);
      grid.appendChild(item);
    }

    function appendTensorList(panel, title, tensors) {
      if (!Array.isArray(tensors) || !tensors.length) return;
      const block = document.createElement('div');
      block.className = 'model-info-item';
      const small = document.createElement('small');
      small.textContent = title;
      const list = document.createElement('div');
      list.className = 'tensor-list';
      tensors.forEach(tensor => {
        const row = document.createElement('div');
        row.textContent = formatTensor(tensor);
        list.appendChild(row);
      });
      block.append(small, list);
      panel.appendChild(block);
    }

    function renderModelInfo(row, entry) {
      document.querySelectorAll('.model-info').forEach(item => item.remove());
      if (fileRoot.value !== 'models' || !entry.model_info) return;
      const info = entry.model_info;
      const panel = document.createElement('div');
      panel.className = 'model-info';
      const title = document.createElement('div');
      title.className = 'model-info-title';
      const titleText = document.createElement('span');
      titleText.textContent = '模型資訊';
      const quant = document.createElement('span');
      quant.textContent = info.quantization || (info.quantized === true ? 'Quantized' : info.quantized === false ? 'Float / non-quantized' : 'Unknown');
      title.append(titleText, quant);
      const grid = document.createElement('div');
      grid.className = 'model-info-grid';
      addModelInfoItem(grid, '格式', info.format || entry.extension || '-');
      addModelInfoItem(grid, '大小', formatBytes(info.file_size || entry.size || 0));
      addModelInfoItem(grid, 'Quantized', info.quantized === true ? 'Yes' : info.quantized === false ? 'No' : 'Unknown');
      addModelInfoItem(grid, 'Tensor 數量', info.tensor_count == null ? '-' : info.tensor_count);
      addModelInfoItem(grid, 'Tensor types', info.tensor_types ? Object.entries(info.tensor_types).map(([key, value]) => `${key}:${value}`).join(', ') : '-');
      addModelInfoItem(grid, 'TFLite version', info.version == null ? '-' : info.version);
      if (info.description) addModelInfoItem(grid, '描述', info.description);
      if (info.file_identifier) addModelInfoItem(grid, 'Identifier', info.file_identifier);
      panel.append(title, grid);
      appendTensorList(panel, 'Inputs', info.inputs);
      appendTensorList(panel, 'Outputs', info.outputs);
      if (info.inspection_note || info.inspection_error) {
        const note = document.createElement('div');
        note.className = 'state ' + (info.inspection_error ? 'error' : '');
        note.textContent = info.inspection_error || info.inspection_note;
        panel.appendChild(note);
      }
      row.insertAdjacentElement('afterend', panel);
    }

    function renderFiles(data) {
      selectedAbsolutePath = '';
      selectedRelativePath = '';
      selectedFile.textContent = '未選取';
      copySelected.disabled = true;
      deleteSelected.disabled = true;
      document.querySelectorAll('.model-info').forEach(item => item.remove());
      if (!data.exists) {
        fileList.innerHTML = '<div class="state">此裝置上不存在這個根目錄。</div>';
        return;
      }
      if (!data.entries.length) {
        fileList.innerHTML = '<div class="state">此目錄沒有符合條件的檔案。</div>';
        return;
      }
      fileList.innerHTML = '';
      data.entries.forEach(entry => {
        const row = document.createElement('button');
        row.type = 'button';
        row.className = 'file-row';
        row.innerHTML = `
          <span class="file-kind">${entry.type === 'directory' ? '目錄' : '檔案'}</span>
          <span><span class="file-name"></span><span class="file-sub"></span></span>
          <span class="file-size">${entry.size == null ? '' : formatBytes(entry.size)}</span>
        `;
        row.querySelector('.file-name').textContent = entry.name;
        row.querySelector('.file-sub').textContent = entry.absolute_path;
        row.addEventListener('click', () => {
          if (entry.type === 'directory') {
            loadFiles(entry.path);
            return;
          }
          if (selectedRelativePath === entry.path) {
            row.classList.remove('selected');
            selectedAbsolutePath = '';
            selectedRelativePath = '';
            selectedFile.textContent = '未選取';
            copySelected.disabled = true;
            deleteSelected.disabled = true;
            document.querySelectorAll('.model-info').forEach(item => item.remove());
            return;
          }
          document.querySelectorAll('.file-row.selected').forEach(item => item.classList.remove('selected'));
          row.classList.add('selected');
          selectedAbsolutePath = entry.absolute_path;
          selectedRelativePath = entry.path;
          selectedFile.textContent = selectedAbsolutePath;
          copySelected.disabled = false;
          deleteSelected.disabled = false;
          renderModelInfo(row, entry);
        });
        fileList.appendChild(row);
      });
    }

    function formatBytes(bytes) {
      if (bytes < 1024) return bytes + ' B';
      if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KB';
      if (bytes < 1024 * 1024 * 1024) return (bytes / 1024 / 1024).toFixed(1) + ' MB';
      return (bytes / 1024 / 1024 / 1024).toFixed(1) + ' GB';
    }

    async function copyText(text) {
      if (!text) return;
      try {
        if (navigator.clipboard && window.isSecureContext) {
          await navigator.clipboard.writeText(text);
        } else {
          const node = document.createElement('textarea');
          node.value = text;
          document.body.appendChild(node);
          node.select();
          document.execCommand('copy');
          node.remove();
        }
        setValidation('', '路徑已複製。', text);
      } catch (error) {
        setValidation('error', '複製失敗。', text);
      }
    }

    document.getElementById('validate-config').addEventListener('click', async event => {
      const button = event.currentTarget;
      setBusy(button, true);
      try {
        await validateConfig({timeoutMs: 10000});
      } catch (error) {
        setValidation('error', validationErrorTitle(error), validationErrorDetail(error));
        markErrorLine(error.detail);
        focusEditorLine(error.detail);
      } finally {
        setBusy(button, false);
      }
    });

    document.getElementById('apply-config').addEventListener('click', async event => {
      if (!window.confirm('現在套用這份 config.json？Pipeline 可能會短暫停止並重新啟動。')) return;
      const button = event.currentTarget;
      setBusy(button, true);
      try {
        await validateConfig({timeoutMs: 10000});
        const data = await postJson('/api/config/apply', {
          config_text: editor.value,
          check_files: checkFiles.checked
        }, {timeoutMs: 30000});
        updateSummary(data.summary);
        setValidation('ok', '設定已線上套用。', JSON.stringify(data.summary, null, 2));
        refreshConfigVersions();
      } catch (error) {
        setValidation('error', validationErrorTitle(error), validationErrorDetail(error));
        markErrorLine(error.detail);
        focusEditorLine(error.detail);
      } finally {
        setBusy(button, false);
      }
    });

    document.getElementById('format-config').addEventListener('click', () => {
      try {
        editor.value = JSON.stringify(JSON.parse(editor.value), null, 2) + '\n';
        syncSnapshotControls();
        clearErrorMarker();
        setValidation('', 'JSON 已格式化。', '');
      } catch (error) {
        setValidation('error', error.message, '');
      }
    });

    editor.addEventListener('input', () => renderLineGutter());
    editor.addEventListener('scroll', () => { lineGutter.scrollTop = editor.scrollTop; });
    document.getElementById('reload-config').addEventListener('click', reloadCurrentConfig);
    document.getElementById('refresh-versions').addEventListener('click', refreshConfigVersions);
    document.getElementById('file-open').addEventListener('click', () => loadFiles());
    document.getElementById('file-refresh').addEventListener('click', () => loadFiles());
    uploadFile.addEventListener('click', uploadSelectedFile);
    downloadProvider.addEventListener('change', syncDownloadProvider);
    downloadFile.addEventListener('click', () => downloadExternalFile('url'));
    downloadFileHf.addEventListener('click', () => downloadExternalFile('huggingface'));
    deleteSelected.addEventListener('click', deleteCurrentFile);
    writeSnapshotSettings.addEventListener('click', () => {
      try {
        writeSnapshotControlsToEditor();
      } catch (error) {
        setValidation('error', error.message || t('snapshotWriteFailed'), '');
      }
    });
    document.getElementById('lang-btn').addEventListener('click', () => {
      lang = lang === 'zh' ? 'en' : 'zh';
      localStorage.setItem('lang', lang);
      applyLang();
    });
    fileRoot.addEventListener('change', () => loadFiles(''));
    fileUp.addEventListener('click', () => loadFiles(currentParent || ''));
    copySelected.addEventListener('click', () => copyText(selectedAbsolutePath));

    applyLang();
    renderLineGutter();
    syncDownloadProvider();
    loadFiles('');
    reloadCurrentConfig();
    refreshConfigVersions();
