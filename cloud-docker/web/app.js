const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => Array.from(document.querySelectorAll(selector));

let state = null;
let currentProfile = null;
let hiddenRuns = new Set();
let activeLogRun = null;
let logTimer = null;
let currentJobContext = null;
let password = sessionStorage.getItem('achievements-panel-password') || '';

const ACCENTS = {
  'pull-shark': '#6ea8ff',
  'pair-extraordinaire': '#a78bfa',
  'galaxy-brain': '#f778ba',
  'quickdraw': '#f0883e',
  'yolo': '#f85149',
  'starstruck': '#d29922',
  'public-sponsor': '#3fb950',
  'light-up-repo': '#e3b341',
};

const MANUAL_INFO = {
  'starstruck': {
    title: 'Starstruck 完成说明',
    desc: '公共仓库中赚取星标，也就是“Starred”“收藏”。',
    body: `
      <div class="hint">这是手动成就，控制台不自动刷 Star。</div>
      <ol class="steps">
        <li>打开你的公开仓库页面。</li>
        <li>让真实 GitHub 用户点击右上角 <strong>Star</strong> 收藏仓库。</li>
        <li>星标来自不同用户才有效，同一用户重复点击不会重复计数。</li>
        <li>档位：Base 16 · Bronze 128 · Silver 512 · Gold 4096。</li>
      </ol>
      <p class="muted-note">GitHub 有反刷机制，请不要使用小号批量点 Star。</p>
    `,
  },
  'public-sponsor': {
    title: 'Public Sponsor 完成说明',
    desc: '通过 GitHub Sponsors 赞助任何开源开发者或组织。',
    body: `
      <div class="hint">这是手动成就，控制台不代替你完成付款。</div>
      <ol class="steps">
        <li>打开 GitHub Sponsors：<a href="https://github.com/open-source/sponsors" target="_blank" rel="noopener">https://github.com/open-source/sponsors</a></li>
        <li>选择任意开源开发者或组织。</li>
        <li>点击 <strong>Sponsor</strong>，选择金额并完成支付。</li>
        <li>赞助隐私请选择 <strong>Public</strong>，私密赞助不会点亮成就。</li>
      </ol>
      <p class="muted-note">通常最低 $1 即可解锁。</p>
    `,
  },
};

function escapeHtml(value) {
  return String(value ?? '')
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#039;');
}

function fmtTime(value) {
  if (!value) return '—';
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString('zh-CN', { hour12: false });
}

const INTERVAL_PRESETS = [
  { value: 1, label: '1 分钟' },
  { value: 15, label: '15 分钟' },
  { value: 60, label: '1 小时' },
  { value: 360, label: '6 小时' },
  { value: 720, label: '12 小时' },
  { value: 1440, label: '24 小时' },
];

function formatInterval(minutes) {
  const value = Number(minutes);
  const preset = INTERVAL_PRESETS.find((item) => item.value === value);
  if (preset) return preset.label;
  if (!Number.isFinite(value) || value <= 0) return '未设置';
  if (value % 60 === 0) return `${value / 60} 小时`;
  return `${value} 分钟`;
}

function intervalField(name, value) {
  const current = Number(value);
  const isPreset = INTERVAL_PRESETS.some((item) => item.value === current);
  const options = INTERVAL_PRESETS.map((item) => `
    <option value="${item.value}" ${item.value === current ? 'selected' : ''}>${escapeHtml(item.label)}</option>
  `).join('');
  const customOption = isPreset
    ? '<option value="custom">自定义时间…</option>'
    : `<option value="custom" selected>自定义（${escapeHtml(formatInterval(current))}）</option>`;
  return `
    <label class="field"><span>执行间隔</span>
      <select data-field="${escapeHtml(name)}" data-interval-select>
        ${options}${customOption}
      </select>
    </label>
    <label class="field" data-interval-custom ${isPreset ? 'hidden' : ''}>
      <span>自定义间隔（分钟）</span>
      <input type="number" min="1" step="1" data-interval-custom-input value="${escapeHtml(current)}" />
    </label>
  `;
}

function toast(message) {
  const el = $('#toast');
  el.textContent = message;
  el.classList.add('show');
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => el.classList.remove('show'), 2600);
}

async function api(path, options = {}) {
  const headers = { 'Content-Type': 'application/json', ...(options.headers || {}) };
  if (password) headers['x-access-password'] = password;
  const response = await fetch(path, { ...options, headers });
  if (response.status === 401) {
    showLogin();
    throw new Error('需要访问密码');
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok || data.ok === false) {
    throw new Error(data.error || `请求失败 HTTP ${response.status}`);
  }
  return data;
}

function showLogin() {
  $('#loginModal').classList.add('open');
}

async function load(showMessage = false) {
  try {
    state = await api('/api/state');
    // 恢复上次选择的账号档案（localStorage 记忆，刷新后不回落到账号 A）。
    if (!currentProfile) {
      const saved = localStorage.getItem('currentProfile');
      if (saved && state.profiles.some((p) => p.id === saved)) currentProfile = saved;
    }
    if (!currentProfile || !state.profiles.some((p) => p.id === currentProfile)) {
      currentProfile = state.profiles[0]?.id || null;
    }
    render();
    if (activeLogRun) refreshLog(false);
    if (showMessage) toast('已刷新');
  } catch (error) {
    if (!String(error.message).includes('访问密码')) toast(error.message);
  }
}

function render() {
  if (!state) return;
  renderStats();
  renderProfileSelect();
  renderTokenSummary();
  renderCards();
  renderHistory();
}

function renderStats() {
  const enabled = state.jobs.filter((job) => job.enabled && job.profile_id === currentProfile).length;
  const running = state.jobs.filter((job) => job.status === 'running').length;
  const success = state.server?.success_count_total ?? 0;
  $('#heroStats').innerHTML = `
    <div class="stat"><strong>${enabled}</strong><span>当前档案已开启</span></div>
    <div class="stat"><strong>${running}</strong><span>正在执行</span></div>
    <div class="stat"><strong>${success}</strong><span>全部档案成功次数</span></div>
  `;
}

function renderProfileSelect() {
  const select = $('#profileSelect');
  select.innerHTML = state.profiles
    .map((profile) => `<option value="${escapeHtml(profile.id)}" ${profile.id === currentProfile ? 'selected' : ''}>${escapeHtml(profile.name)} · ${escapeHtml(profile.owner)}/${escapeHtml(profile.repo)}</option>`)
    .join('');
}

function renderTokenSummary() {
  $('#tokenSummary').innerHTML = Object.entries(state.tokens)
    .map(([name, ready]) => `<span class="token-chip ${ready ? 'ok' : ''}">${escapeHtml(name)} ${ready ? '已配置' : '未配置'}</span>`)
    .join('');
}

function statusPill(job, achievement) {
  if (achievement.manual) return '<span class="pill manual">手动成就</span>';
  if (job.status === 'running') return '<span class="pill running">执行中</span>';
  if (job.status === 'success') return '<span class="pill success">上次成功</span>';
  if (job.status === 'error') return '<span class="pill error">上次失败</span>';
  return '<span class="pill">待执行</span>';
}

function renderCards() {
  const grid = $('#achievementGrid');
  const jobs = state.jobs.filter((job) => job.profile_id === currentProfile);
  grid.innerHTML = state.achievements.map((achievement) => {
    const job = jobs.find((item) => item.achievement_id === achievement.id);
    if (!job) return '';
    const isLightUp = achievement.id === 'light-up-repo';
    const tiers = achievement.tiers
      .map((tier) => `<span class="tier">${escapeHtml(tier.tier)} · ${escapeHtml(tier.threshold)}</span>`)
      .join('');
    const next = job.next_run_at ? fmtTime(job.next_run_at) : '未排程';
    const note = job.last_message || '尚未执行';
    return `
      <article class="card" style="--card-accent:${ACCENTS[achievement.id] || '#6ea8ff'}">
        <div class="card-head">
          <img class="badge-icon" src="${escapeHtml(achievement.icon)}" alt="" />
          <div class="card-title">
            <h3>${escapeHtml(achievement.name)}</h3>
            <p>${escapeHtml(achievement.short)}</p>
          </div>
          ${achievement.manual || isLightUp ? '' : `
          <label class="switch" title="开启 / 关闭自动执行">
            <input type="checkbox" data-toggle="${escapeHtml(achievement.id)}" ${job.enabled ? 'checked' : ''} />
            <span class="slider"></span>
          </label>
          `}
        </div>
        ${isLightUp ? '' : `
        <div class="card-meta">
          ${statusPill(job, achievement)}
          <span class="pill">每 ${escapeHtml(formatInterval(job.interval_minutes))}</span>
          <span class="pill">每次 ${escapeHtml(job.count)} 个</span>
          <span class="pill">下次 ${escapeHtml(next)}</span>
        </div>
        <div class="tiers">${tiers}</div>
        `}
        <div class="card-actions">
          ${achievement.manual ? `
          <button class="btn primary" data-info="${escapeHtml(achievement.id)}">查看说明</button>
          ` : isLightUp ? `
          <button class="btn primary" data-run="${escapeHtml(achievement.id)}"
            ${job.status === 'running' || Number(job.success_count) >= 1 ? 'disabled' : ''}>
            ${job.status === 'running' ? '执行中…' : Number(job.success_count) >= 1 ? '已点亮' : '立即执行'}
          </button>
          <button class="btn ghost" data-history="${escapeHtml(achievement.id)}">运行记录</button>
          ` : `
          <button class="btn primary" data-run="${escapeHtml(achievement.id)}" ${job.status === 'running' ? 'disabled' : ''}>
            ${job.status === 'running' ? '执行中…' : '立即执行'}
          </button>
          <button class="btn ghost" data-config="${escapeHtml(achievement.id)}">配置</button>
          <button class="btn ghost" data-history="${escapeHtml(achievement.id)}">运行记录</button>
          `}
        </div>
        ${isLightUp ? '<div class="card-note">&nbsp;</div>' : `
        <div class="card-note" title="${escapeHtml(note)}">${escapeHtml(note)}</div>
        `}
      </article>
    `;
  }).join('');

  $$('[data-toggle]').forEach((input) => {
    input.addEventListener('change', async () => {
      const id = input.dataset.toggle;
      try {
        await api('/api/job', {
          method: 'POST',
          body: JSON.stringify({ profile_id: currentProfile, achievement_id: id, enabled: input.checked ? 1 : 0 }),
        });
        toast(input.checked ? '已开启自动执行' : '已关闭自动执行');
        await load();
      } catch (error) {
        toast(error.message);
        input.checked = !input.checked;
      }
    });
  });

  $$('[data-run]').forEach((button) => {
    button.addEventListener('click', async () => {
      const id = button.dataset.run;
      const achievement = state.achievements.find((item) => item.id === id);
      if (achievement.manual) {
        toast(`${achievement.name}：请在 GitHub 页面手动完成，本控制台不模拟该成就。`);
        return;
      }
      try {
        const result = await api('/api/run', {
          method: 'POST',
          body: JSON.stringify({ profile_id: currentProfile, achievement_id: id }),
        });
        toast('已加入执行队列');
        await load();
        openLog(result.run_id);
      } catch (error) {
        toast(error.message);
      }
    });
  });

  $$('[data-config]').forEach((button) => {
    button.addEventListener('click', () => openJobModal(button.dataset.config));
  });

  $$('[data-info]').forEach((button) => {
    button.addEventListener('click', () => openInfoModal(button.dataset.info));
  });

  $$('[data-history]').forEach((button) => {
    button.addEventListener('click', () => openHistoryModal(button.dataset.history));
  });
}

function openHistoryModal(achievementId) {
  const achievement = state.achievements.find((item) => item.id === achievementId);
  if (!achievement) return;
  const runs = state.runs
    .filter((run) => run.profile_id === currentProfile && run.achievement_id === achievementId)
    .slice(0, 100);
  $('#historyModalTitle').textContent = `${achievement.name} · 运行记录`;
  $('#historyModalDesc').textContent = `当前档案：${currentProfile} · 仅显示最近 100 条`;
  $('#historyModalBody').innerHTML = `
    <div class="full history-table-wrap">
      ${runs.length ? `
        <table class="history-table">
          <thead><tr><th>时间</th><th>来源</th><th>状态</th><th>结果</th><th></th></tr></thead>
          <tbody>
            ${runs.map((run) => `
              <tr data-history-log="${run.id}">
                <td>${escapeHtml(fmtTime(run.started_at))}</td>
                <td>${escapeHtml(run.source === 'schedule' ? '定时' : '手动')}</td>
                <td><span class="badge-status ${escapeHtml(run.status)}">${escapeHtml(run.status)}</span></td>
                <td>${escapeHtml(run.message || '—')}</td>
                <td>查看日志</td>
              </tr>
            `).join('')}
          </tbody>
        </table>
      ` : '<div class="empty">暂无运行记录</div>'}
    </div>
  `;
  $$('[data-history-log]').forEach((row) => {
    row.addEventListener('click', () => {
      $('#historyModal').classList.remove('open');
      openLog(row.dataset.historyLog);
    });
  });
  $('#historyModal').classList.add('open');
}

function openInfoModal(achievementId) {
  const info = MANUAL_INFO[achievementId];
  if (!info) return;
  $('#infoModalTitle').textContent = info.title;
  $('#infoModalDesc').textContent = info.desc;
  $('#infoModalBody').innerHTML = info.body;
  $('#infoModal').classList.add('open');
}

function renderHistory() {
  const tbody = $('#historyTable tbody');
  const runs = state.runs.filter((run) => !hiddenRuns.has(run.id));
  if (!runs.length) {
    tbody.innerHTML = '<tr><td colspan="7" class="empty">暂无执行记录</td></tr>';
    return;
  }
  const achievementName = (id) => state.achievements.find((item) => item.id === id)?.name || id;
  const profileName = (id) => state.profiles.find((item) => item.id === id)?.name || id;
  tbody.innerHTML = runs.map((run) => `
    <tr data-log="${run.id}">
      <td>${escapeHtml(fmtTime(run.started_at))}</td>
      <td>${escapeHtml(profileName(run.profile_id))}</td>
      <td>${escapeHtml(achievementName(run.achievement_id))}</td>
      <td>${escapeHtml(run.source === 'schedule' ? '定时' : '手动')}</td>
      <td><span class="badge-status ${escapeHtml(run.status)}">${escapeHtml(run.status)}</span></td>
      <td>${escapeHtml(run.message || '—')}</td>
      <td>查看日志</td>
    </tr>
  `).join('');
  $$('[data-log]').forEach((row) => row.addEventListener('click', () => openLog(row.dataset.log)));
}

function openLog(runId) {
  activeLogRun = runId;
  $('#logDrawer').classList.add('open');
  $('#drawerMask').classList.add('open');
  refreshLog(true);
  clearInterval(logTimer);
  logTimer = setInterval(() => refreshLog(false), 3000);
}

async function refreshLog(initial) {
  if (!activeLogRun) return;
  try {
    const data = await api(`/api/logs?run_id=${encodeURIComponent(activeLogRun)}`);
    const run = data.run;
    $('#logSubtitle').textContent = `${run.profile_id} / ${run.achievement_id} · ${run.status} · ${fmtTime(run.started_at)}`;
    $('#logContent').textContent = run.output || '（暂无日志输出）';
    if (run.status !== 'running') {
      clearInterval(logTimer);
      logTimer = null;
    }
  } catch (error) {
    if (initial) toast(error.message);
  }
}

function closeLog() {
  $('#logDrawer').classList.remove('open');
  $('#drawerMask').classList.remove('open');
  activeLogRun = null;
  clearInterval(logTimer);
  logTimer = null;
}

function tokenSelect(name, value) {
  const options = Object.keys(state.tokens).map((token) => `<option value="${escapeHtml(token)}" ${token === value ? 'selected' : ''}>${escapeHtml(token)}${state.tokens[token] ? ' ✓' : ' (未配置)'}</option>`).join('');
  return `<label class="field"><span>${escapeHtml(name)}</span><select data-field="${escapeHtml(name)}">${options}</select></label>`;
}

function textField(label, field, value, type = 'text') {
  return `<label class="field"><span>${escapeHtml(label)}</span><input type="${type}" data-field="${escapeHtml(field)}" value="${escapeHtml(value)}" /></label>`;
}

function openJobModal(achievementId) {
  const achievement = state.achievements.find((item) => item.id === achievementId);
  const job = state.jobs.find((item) => item.profile_id === currentProfile && item.achievement_id === achievementId);
  if (!achievement || !job) return;
  currentJobContext = { profile_id: currentProfile, achievement_id: achievementId };
  $('#jobModalTitle').textContent = `${achievement.name} 配置`;
  $('#jobModalDesc').textContent = achievement.short;
  $('#jobModalBody').innerHTML = `
    <div class="hint">${achievement.manual ? '这是手动成就，自动调度不会执行真实操作。开关仅用于标记关注状态。' : 'Token 只填写环境变量名称，实际值来自 docker-compose 或 .env 文件。'}</div>
    ${textField('目标仓库 Owner', 'owner', job.owner)}
    ${textField('目标仓库名称', 'repo', job.repo)}
    ${textField('默认分支', 'branch', job.branch)}
    ${tokenSelect('token_env', job.token_env)}
    ${intervalField('interval_minutes', job.interval_minutes)}
    ${textField('每次执行数量', 'count', job.count, 'number')}
    ${textField('PR 间隔秒数', 'delay', job.delay, 'number')}
    ${textField('Quickdraw 关闭延迟（秒，3-240）', 'close_delay_seconds', job.close_delay_seconds, 'number')}
    ${textField('共同作者用户名（留空自动取对方账号）', 'co_author_name', job.co_author_name)}
    ${textField('共同作者 noreply 邮箱（留空自动生成）', 'co_author_email', job.co_author_email)}
    ${tokenSelect('questioner_token_env', job.questioner_token_env)}
    ${tokenSelect('answerer_token_env', job.answerer_token_env)}
  `;
  const intervalSelect = $('#jobModalBody [data-interval-select]');
  if (intervalSelect) {
    intervalSelect.addEventListener('change', () => {
      const customField = $('#jobModalBody [data-interval-custom]');
      if (customField) customField.hidden = intervalSelect.value !== 'custom';
    });
  }
  $('#jobModal').classList.add('open');
}

async function saveJob() {
  if (!currentJobContext) return;
  const payload = { ...currentJobContext };
  $$('#jobModalBody [data-field]').forEach((input) => {
    const field = input.dataset.field;
    payload[field] = input.type === 'number' ? Number(input.value) : input.value;
  });
  const intervalSelect = $('#jobModalBody [data-interval-select]');
  if (intervalSelect) {
    if (intervalSelect.value === 'custom') {
      const customInput = $('#jobModalBody [data-interval-custom-input]');
      payload.interval_minutes = Math.max(1, Number(customInput?.value || 1));
    } else {
      payload.interval_minutes = Number(intervalSelect.value);
    }
  }
  try {
    await api('/api/job', { method: 'POST', body: JSON.stringify(payload) });
    $('#jobModal').classList.remove('open');
    toast('配置已保存');
    await load();
  } catch (error) {
    toast(error.message);
  }
}

function profileFields(profile) {
  return `
    ${textField('档案名称', 'name', profile.name)}
    ${textField('Owner', 'owner', profile.owner)}
    ${textField('Repo', 'repo', profile.repo)}
    ${tokenSelect('primary_token_env', profile.primary_token_env)}
    ${tokenSelect('questioner_token_env', profile.questioner_token_env)}
    ${tokenSelect('answerer_token_env', profile.answerer_token_env)}
    ${textField('默认共同作者用户名', 'co_author_name', profile.co_author_name)}
    ${textField('默认共同作者邮箱', 'co_author_email', profile.co_author_email)}
  `;
}

function openProfileModal() {
  const profile = state.profiles.find((item) => item.id === currentProfile) || state.profiles[0];
  $('#profileModalBody').innerHTML = `
    <div class="hint">修改档案不会改变已保存的任务配置；如需同步到各成就，请在成就卡片里单独配置。</div>
    ${profileFields(profile)}
  `;
  $('#profileModal').dataset.profileId = profile.id;
  $('#profileModal').classList.add('open');
}

async function saveProfile() {
  const id = $('#profileModal').dataset.profileId;
  const payload = { id };
  $$('#profileModalBody [data-field]').forEach((input) => {
    payload[input.dataset.field] = input.value;
  });
  try {
    await api('/api/profile', { method: 'POST', body: JSON.stringify(payload) });
    $('#profileModal').classList.remove('open');
    toast('档案已保存');
    await load();
  } catch (error) {
    toast(error.message);
  }
}

async function runAllEnabled() {
  const jobs = state.jobs.filter((job) => job.profile_id === currentProfile && job.enabled);
  if (!jobs.length) {
    toast('当前档案没有已开启的成就');
    return;
  }
  const manual = new Set(state.achievements.filter((item) => item.manual).map((item) => item.id));
  let queued = 0;
  for (const job of jobs) {
    if (manual.has(job.achievement_id) || job.status === 'running') continue;
    try {
      await api('/api/run', { method: 'POST', body: JSON.stringify({ profile_id: currentProfile, achievement_id: job.achievement_id }) });
      queued += 1;
    } catch (error) {
      toast(error.message);
    }
  }
  toast(`已加入 ${queued} 个任务`);
  await load();
}

$('#refreshBtn').addEventListener('click', () => load(true));
$('#profileBtn').addEventListener('click', openProfileModal);
$('#profileSelect').addEventListener('change', (event) => {
  currentProfile = event.target.value;
  localStorage.setItem('currentProfile', currentProfile);
  render();
});
$('#runAllBtn').addEventListener('click', runAllEnabled);
$('#closeLogBtn').addEventListener('click', closeLog);
$('#drawerMask').addEventListener('click', closeLog);
$('#saveJobBtn').addEventListener('click', saveJob);
$('#saveProfileBtn').addEventListener('click', saveProfile);
$('#clearHistoryBtn').addEventListener('click', () => {
  state.runs.forEach((run) => hiddenRuns.add(run.id));
  renderHistory();
  toast('已隐藏当前记录');
});
$$('[data-close-modal]').forEach((button) => {
  button.addEventListener('click', () => button.closest('.modal').classList.remove('open'));
});
$('#loginBtn').addEventListener('click', async () => {
  password = $('#passwordInput').value;
  sessionStorage.setItem('achievements-panel-password', password);
  $('#loginModal').classList.remove('open');
  await load(true);
});

load();
setInterval(() => {
  if (document.visibilityState === 'visible') load();
}, 5000);
