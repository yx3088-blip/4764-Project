'use strict';

function startUsbLive(api, isOverviewVisible) {
  const panel = document.getElementById('usb-live');
  const field = (id) => panel.querySelector('#usb-' + id);
  const zeroButton = field('zero');
  const counts = new Intl.NumberFormat('zh-CN', {maximumFractionDigits: 1});
  const kcounts = new Intl.NumberFormat('zh-CN', {maximumFractionDigits: 3, signDisplay: 'exceptZero'});
  const labels = {
    connecting: '连接中', zeroing: '正在采集零点', live: '采集中',
    stale: '数据已过期', error: '连接异常', stopped: '采集已停止'
  };
  let snapshot;
  let pendingRead;
  let resetting = false;
  let nextRead = 0;

  function plot(samples) {
    const end = samples.length ? samples[samples.length - 1].elapsed_ms : 0;
    const start = end - 60000;
    const recent = samples.filter(sample =>
      sample.elapsed_ms >= start && Number.isFinite(sample.elapsed_ms) && Number.isFinite(sample.delta));
    const peak = Math.max(1, ...recent.map(sample => Math.abs(sample.delta)));
    const points = recent.map(sample => {
      const x = 2 + 556 * (sample.elapsed_ms - start) / 60000;
      const y = 52 - 48 * sample.delta / peak;
      return x.toFixed(1) + ',' + y.toFixed(1);
    });
    field('trace').setAttribute('points', points.join(' '));
    field('scale').textContent = recent.length ? '±' + counts.format(peak) + ' 计数' : '';
  }

  function render(data, status = data.status, message = data.message) {
    panel.hidden = !data.enabled;
    if (panel.hidden) return;
    const fresh = status === 'live';
    panel.dataset.status = status;
    const statusText = labels[status] || '等待数据';
    if (field('status').textContent !== statusText) field('status').textContent = statusText;
    field('delta').textContent = fresh && Number.isFinite(data.delta) ? kcounts.format(data.delta / 1000) : '—';
    field('raw').textContent = fresh && Number.isFinite(data.raw) ? counts.format(data.raw) : '—';
    field('baseline').textContent = Number.isFinite(data.zero) ? counts.format(data.zero) : '—';
    field('message').textContent = message || '';
    zeroButton.disabled = resetting || !fresh || data.sample_count < 10;
    plot(data.samples || []);
  }

  async function request(path, body) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 3500);
    try {
      return await api(path, body, controller.signal);
    } finally {
      clearTimeout(timer);
    }
  }

  async function read() {
    try {
      snapshot = await request('/api/usb-live');
      render(snapshot);
      nextRead = performance.now() + (snapshot.enabled ? 0 : 15000);
    } catch (error) {
      if (snapshot?.enabled) render(snapshot, 'error', '无法取得最新数据，请检查本地服务和 USB 连接。');
      nextRead = performance.now() + 1500;
    }
  }

  function poll() {
    if (pendingRead || resetting || document.hidden || !isOverviewVisible() || performance.now() < nextRead) return;
    pendingRead = read().finally(() => { pendingRead = null; });
  }

  zeroButton.addEventListener('click', async () => {
    resetting = true;
    zeroButton.disabled = true;
    field('feedback').textContent = '';
    try {
      await pendingRead;
      snapshot = await request('/api/usb-live/zero', {});
      render(snapshot);
      field('feedback').textContent = '已用最近 10 个有效样本更新零点。';
    } catch (error) {
      field('feedback').textContent = error.name === 'AbortError' ? '请求超时，请检查最新零点。' : error.message;
    } finally {
      resetting = false;
      nextRead = 0;
      poll();
    }
  });
  document.addEventListener('visibilitychange', poll);
  setInterval(poll, 500);
  poll();
}
