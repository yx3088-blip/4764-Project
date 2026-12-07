'use strict';

function startUsbLive(api, isOverviewVisible) {
  const panel = document.getElementById('usb-live');
  const field = (id) => panel.querySelector('#usb-' + id);
  const zeroButton = field('zero');
  const resetButton = field('cal-reset');
  const leftButton = field('cal-left');
  const rightButton = field('cal-right');
  const enableButton = field('link-enable');
  const disableButton = field('link-disable');
  const laneSelect = field('lane');
  const counts = new Intl.NumberFormat('zh-CN', {maximumFractionDigits: 1});
  const kcounts = new Intl.NumberFormat('zh-CN', {maximumFractionDigits: 3, signDisplay: 'exceptZero'});
  const labels = {
    connecting: '连接中', zeroing: '正在采集零点', live: '采集中',
    stale: '数据已过期', error: '连接异常', stopped: '采集已停止', calibration_error: '校准文件异常'
  };
  const linkLabels = {disabled: '未启用', waiting: '等待稳定基线', active: '真实库存联动中',
    paused: '已暂停，需核对', fault: '传感器异常，等待恢复'};
  const buttons = [zeroButton, resetButton, leftButton, rightButton, enableButton, disableButton];
  let snapshot;
  let currentStatus;
  let inventory;
  let inventoryKnown = false;
  let lanes = [];
  let lanesKnown = false;
  let pendingRead;
  let busy = false;
  let nextRead = 0;
  let nextLaneRead = 0;

  function plot(samples) {
    const end = samples.length ? samples[samples.length - 1].elapsed_ms : 0;
    const start = end - 60000;
    const recent = samples.filter(sample =>
      sample.elapsed_ms >= start && Number.isFinite(sample.elapsed_ms) && Number.isFinite(sample.delta));
    const peak = Math.max(1, ...recent.flatMap(sample =>
      [sample.delta, sample.delta_b].filter(Number.isFinite).map(Math.abs)));
    for (const [key, id] of [['delta', 'trace'], ['delta_b', 'trace-b']]) {
      const points = recent.filter(sample => Number.isFinite(sample[key])).map(sample => {
        const x = 2 + 556 * (sample.elapsed_ms - start) / 60000;
        const y = 52 - 48 * sample[key] / peak;
        return x.toFixed(1) + ',' + y.toFixed(1);
      });
      field(id).setAttribute('points', points.join(' '));
    }
    field('scale').textContent = recent.length ? '±' + counts.format(peak) + ' 计数' : '';
  }

  function renderLanes() {
    if (!lanesKnown) return;
    const selected = inventory?.enabled ? inventory.lane_id : Number(laneSelect.value);
    const fragment = document.createDocumentFragment();
    for (const lane of lanes) {
      const option = document.createElement('option');
      option.value = String(lane.id);
      option.disabled = !lane.product;
      option.textContent = lane.product
        ? `货道 ${lane.id} · ${lane.product.name} · ${counts.format(lane.product.unit_g)} g/件 · ${lane.count ?? '待核对'} 件`
        : `货道 ${lane.id} · 请先在 My Pantry 配置商品`;
      fragment.append(option);
    }
    laneSelect.replaceChildren(fragment);
    const current = lanes.find(lane => lane.id === selected);
    laneSelect.value = String(current && (current.product || inventory?.enabled)
      ? selected : lanes.find(lane => lane.product)?.id || '');
  }

  function controls(fresh = currentStatus === 'live') {
    const cal = snapshot?.calibration || {};
    const linked = inventoryKnown && inventory?.enabled;
    const canChangeCalibration = !busy && inventoryKnown && !linked;
    const ready = canChangeCalibration && fresh && snapshot?.recent_count >= 10;
    zeroButton.disabled = !ready;
    resetButton.disabled = !canChangeCalibration;
    leftButton.disabled = !ready || !snapshot?.dual || cal.ready;
    rightButton.disabled = !ready || !snapshot?.dual || !cal.reference_saved || cal.ready;
    field('mass').disabled = !canChangeCalibration || cal.ready;
    laneSelect.disabled = busy || !inventoryKnown || Boolean(linked);
    const selected = lanes.find(lane => lane.id === Number(laneSelect.value));
    const canEnable = !busy && inventoryKnown && fresh && cal.ready && snapshot?.dual &&
      lanesKnown && selected?.product && (!linked || ['paused', 'fault'].includes(inventory.status));
    enableButton.disabled = !canEnable;
    enableButton.textContent = linked ? '核对后重新启用' : '启用真实库存联动';
    disableButton.disabled = busy || !inventoryKnown || !linked;
  }

  function renderInventory() {
    const section = field('inventory-heading').closest('section');
    section.dataset.status = inventoryKnown ? inventory.status : 'unknown';
    field('inventory-badge').textContent = inventoryKnown ? (linkLabels[inventory.status] || inventory.status) : '无法取得联动状态';
    field('inventory-message').textContent = inventoryKnown ? inventory.message || '' :
      '请检查本地服务连接。状态恢复前暂不能修改校准或库存联动。';
    field('inventory-notify').textContent = inventoryKnown
      ? inventory.notification_enabled
        ? '手机提醒已配置。实际取出事件进入通知队列；可在 Settings 测试推送。'
        : '手机提醒尚未配置；库存联动仍可使用。请在 Settings 检查 ntfy 设置。'
      : '';
    if (inventory?.enabled) laneSelect.value = String(inventory.lane_id);
    controls();
  }

  function render(data, status = data.status, message = data.message) {
    panel.hidden = !data.enabled;
    if (panel.hidden) return;
    currentStatus = status;
    const fresh = status === 'live';
    panel.dataset.status = status;
    field('status').textContent = labels[status] || '等待数据';
    for (const suffix of ['', '-b']) {
      const key = suffix ? '_b' : '';
      field('delta' + suffix).textContent = fresh && Number.isFinite(data['delta' + key]) ? kcounts.format(data['delta' + key] / 1000) : '—';
      field('raw' + suffix).textContent = fresh && Number.isFinite(data['raw' + key]) ? counts.format(data['raw' + key]) : '—';
      field('baseline' + suffix).textContent = Number.isFinite(data['zero' + key]) ? counts.format(data['zero' + key]) : '—';
    }
    field('weight').textContent = fresh && Number.isFinite(data.weight_g) ? counts.format(data.weight_g) : '—';
    const cal = data.calibration || {};
    field('calibration-status').textContent = cal.ready
      ? cal.saved
        ? cal.loaded ? '已恢复本地校准，下次打开也无需重校准。请保留托盘和传感器的安装方式。'
          : '校准已保存，下次启动自动恢复。可在不同位置复测已知重量。'
        : '校准已生效，但尚未保存。请检查下方提示。'
      : cal.reference_saved ? '已保存左侧 ' + counts.format(cal.reference_mass_g) + ' g；请移到右侧并等待 12 秒。'
        : !data.dual && fresh ? '尚未收到 A/B 两路数据，请检查新版驱动是否已上传。'
          : '尚无有效校准。首次使用请展开下方校准工具，先空托盘归零，再完成左右两点校准。';
    field('calibration-error').hidden = !cal.error;
    field('calibration-error').textContent = cal.error || '';
    field('message').textContent = message || '';
    controls(fresh);
    plot(data.samples || []);
  }

  async function request(path, body) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 3500);
    try { return await api(path, body, controller.signal); }
    finally { clearTimeout(timer); }
  }

  async function read() {
    const updateLanes = performance.now() >= nextLaneRead;
    const jobs = [request('/api/usb-live'), request('/api/usb-inventory')];
    if (updateLanes) jobs.push(request('/api/state'));
    const results = await Promise.allSettled(jobs);
    inventoryKnown = results[1].status === 'fulfilled';
    if (inventoryKnown) inventory = results[1].value;
    if (updateLanes) {
      nextLaneRead = performance.now() + 15000;
      if (results[2].status === 'fulfilled') {
        lanes = results[2].value.lanes || [];
        lanesKnown = true;
        renderLanes();
      }
    }
    renderInventory();
    if (results[0].status === 'fulfilled') {
      snapshot = results[0].value;
      render(snapshot);
      nextRead = performance.now() + (snapshot.enabled ? 0 : 15000);
    } else {
      if (snapshot?.enabled) render(snapshot, 'error', '无法取得最新数据，请检查本地服务和 USB 连接。');
      nextRead = performance.now() + 1500;
    }
  }

  function poll() {
    if (pendingRead || busy || document.hidden || !isOverviewVisible() || performance.now() < nextRead) return;
    pendingRead = read().finally(() => { pendingRead = null; });
  }

  async function change(path, body, success, target = 'feedback') {
    if (busy) return;
    busy = true;
    buttons.forEach(button => { button.disabled = true; });
    laneSelect.disabled = true;
    field(target).textContent = '';
    try {
      await pendingRead;
      const result = await request(path, body);
      if (path === '/api/usb-inventory') {
        inventory = result;
        inventoryKnown = true;
        renderInventory();
      } else {
        snapshot = result;
        render(snapshot);
      }
      field(target).textContent = success;
    } catch (error) {
      field(target).textContent = error.name === 'AbortError' ? '请求超时，请检查最新状态后再操作。' : error.message;
    } finally {
      busy = false;
      nextRead = nextLaneRead = 0;
      poll();
    }
  }

  zeroButton.addEventListener('click', () => change('/api/usb-live/zero', {},
    '空载零点已更新。已有换算系数会保留；启用库存联动前请重新核对实际件数。'));
  resetButton.addEventListener('click', () => change('/api/usb-live/calibration/reset', {},
    '旧参数已清除。请保持空托盘，等待 12 秒后归零，再重新完成左右两点校准。'));
  for (const [button, stage] of [[leftButton, 'left'], [rightButton, 'right']]) {
    button.addEventListener('click', () => {
      const input = field('mass');
      if (!input.value || !input.reportValidity()) {
        field('feedback').textContent = '请填写参考物的实际质量，不能用包装容量代替。';
        return;
      }
      change('/api/usb-live/calibrate', {stage, mass_g: Number(input.value)},
        stage === 'left' ? '左侧已保存。移到右侧，手离开并等待 12 秒后保存右侧。' :
        '两点校准已完成。请检查上方保存状态，再验证中间位置的已知重量和卸载回零。');
    });
  }
  laneSelect.addEventListener('change', () => controls());
  enableButton.addEventListener('click', () => change('/api/usb-inventory',
    {enabled: true, lane_id: Number(laneSelect.value)}, '联动设置已更新，请以上方当前状态为准。', 'inventory-feedback'));
  disableButton.addEventListener('click', () => change('/api/usb-inventory',
    {enabled: false}, '已暂停真实重量联动。暂停期间的取放不会自动记账。', 'inventory-feedback'));
  document.addEventListener('visibilitychange', poll);
  setInterval(poll, 500);
  poll();
}
