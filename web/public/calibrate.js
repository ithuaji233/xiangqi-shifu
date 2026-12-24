(function () {
  'use strict';
  var token = new URLSearchParams(location.search).get('token') || '';
  var img = document.getElementById('shot');
  var stage = document.getElementById('stage');
  var m1 = document.getElementById('marker1');
  var m2 = document.getElementById('marker2');
  var statusEl = document.getElementById('status');
  var resultEl = document.getElementById('result');
  var frameSel = document.getElementById('frame');
  var p1 = null;
  var p2 = null;

  function setStatus(text) { statusEl.textContent = text; }

  function frameSrc() {
    var f = frameSel.value;
    var q = '/calibrate/frame?token=' + encodeURIComponent(token);
    if (f) q += '&frame=' + encodeURIComponent(f);
    return q + '&t=' + Date.now();
  }

  function loadFrame() {
    p1 = null; p2 = null;
    m1.style.display = 'none'; m2.style.display = 'none';
    setStatus('加载截图中…');
    img.src = frameSrc();
  }

  img.addEventListener('load', function () {
    setStatus('截图 ' + img.naturalWidth + '×' + img.naturalHeight + '，请点击左上交叉点');
  });
  img.addEventListener('error', function () {
    setStatus('截图加载失败：请检查 token 或捕获通道（真机需连接 adb）');
  });

  function placeMarker(el, pt) {
    if (!pt) { el.style.display = 'none'; return; }
    el.style.display = 'block';
    el.style.left = (pt.x / img.naturalWidth * 100) + '%';
    el.style.top = (pt.y / img.naturalHeight * 100) + '%';
  }

  img.addEventListener('click', function (e) {
    if (!img.naturalWidth) return;
    var rect = img.getBoundingClientRect();
    var x = (e.clientX - rect.left) * (img.naturalWidth / rect.width);
    var y = (e.clientY - rect.top) * (img.naturalHeight / rect.height);
    x = Math.round(x * 10) / 10;
    y = Math.round(y * 10) / 10;
    if (!p1 || (p1 && p2)) {
      p1 = { x: x, y: y }; p2 = null;
      placeMarker(m1, p1); placeMarker(m2, null);
      setStatus('已选左上 (' + p1.x + ', ' + p1.y + ')，请点击右下交叉点');
    } else {
      p2 = { x: x, y: y };
      placeMarker(m2, p2);
      var dx = (p2.x - p1.x) / 8, dy = (p2.y - p1.y) / 9;
      setStatus('已选右下 (' + p2.x + ', ' + p2.y + ')，dx=' + dx.toFixed(3) + ' dy=' + dy.toFixed(3));
    }
  });

  function loadFrames() {
    fetch('/api/frames', { headers: { 'X-Session-Token': token } })
      .then(function (r) { return r.json(); })
      .then(function (data) {
        if (!data || !data.frames) return;
        data.frames.forEach(function (f) {
          var opt = document.createElement('option');
          opt.value = f.countdown;
          opt.textContent = f.countdown + ' · ' + f.file;
          frameSel.appendChild(opt);
        });
      })
      .catch(function () {});
  }

  frameSel.addEventListener('change', loadFrame);

  document.getElementById('save').addEventListener('click', function () {
    if (!p1 || !p2) {
      resultEl.textContent = '请先点击左上与右下两个交叉点';
      return;
    }
    var body = {
      x1: p1.x, y1: p1.y, x2: p2.x, y2: p2.y,
      profile_id: document.getElementById('profile_id').value.trim(),
      device_model: document.getElementById('device_model').value.trim(),
      app_package: document.getElementById('app_package').value.trim(),
      skin_id: document.getElementById('skin_id').value.trim(),
      flip: document.getElementById('flip').checked,
      known_fen: document.getElementById('known_fen').value.trim(),
      frame: frameSel.value || null
    };
    resultEl.textContent = '保存中…';
    fetch('/calibrate/save', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Session-Token': token },
      body: JSON.stringify(body)
    })
      .then(function (r) { return r.json(); })
      .then(function (data) {
        resultEl.textContent = JSON.stringify(data, null, 2);
        if (data && data.ok) setStatus('标定已保存：' + data.profile.profile_id);
      })
      .catch(function (err) {
        resultEl.textContent = '保存失败：' + err;
      });
  });

  loadFrames();
  loadFrame();
})();
