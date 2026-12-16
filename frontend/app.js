/* PhotoBox Studio Kiosk — Frontend State Machine & RFID HID Listener */

const state = {
  current: "STANDBY_SCREEN",
  settings: {},
  frames: [],
  selectedFrame: null,
  sessionId: null,
  capturedPhotos: [],
  slotAssignments: [],
  activeFilter: "original",
  copies: 1,
  liveviewTimer: null,
  webrtcStream: null,
  webrtcCameraKey: "",
  webrtcOpenedAt: 0,
  webrtcInitPromise: null,
  keepAliveVideo: null,
  editTimer: null,
  sessionDeadline: 0,
  rfidBuffer: "",
  rfidLastKeyTime: 0,
  lastRfidSubmit: 0,
};

const el = (id) => document.getElementById(id);

function showToast(msg, duration = 2800) {
  const t = el("toast");
  t.textContent = msg;
  t.classList.remove("hidden");
  clearTimeout(t._timer);
  t._timer = setTimeout(() => t.classList.add("hidden"), duration);
}

function playSound(name) {
  try {
    const audio = new Audio(`/sounds/${name}`);
    audio.play().catch(() => {});
  } catch (_) {}
}

function switchScreen(screenState) {
  state.current = screenState;
  const map = {
    STANDBY_SCREEN: "screenStandby",
    VOUCHER_GATE: "screenVoucher",
    PHOTO_READY: "screenReady",
    FRAME_SELECTION: "screenFrame",
    CAPTURE_SESSION: "screenCapture",
    PHOTO_SELECTION_EDIT: "screenEdit",
    PROCESSING_PRINT: "screenProcessing",
  };
  Object.values(map).forEach((id) => el(id).classList.add("hidden"));
  el(map[screenState]).classList.remove("hidden");

  el("exitBtn").classList.toggle("hidden", screenState !== "STANDBY_SCREEN");
  el("adminBtn").classList.toggle("hidden", screenState !== "STANDBY_SCREEN");
}

function showDeviceStatus(id, message, status) {
  el(id + "StatusText").textContent = (id === "cam" ? "Kamera: " : "Printer: ") + message;
  el(id + "Dot").className = "dot " + status;
}

let lastCameraHealth;
let lastVideoTime = -1;
let lastProgressAt = 0;

function updateCameraStatus() {
  const camera = lastCameraHealth;
  if (!camera) return;
  if (camera.mode !== "WEBCAM") {
    // A mock feed or reachable DSLR service does not confirm physical camera readiness.
    showDeviceStatus("cam", camera.message, camera.ok ? "pending" : "error");
    return;
  }

  const track = state.webrtcStream?.getVideoTracks()[0];
  const video = state.keepAliveVideo;
  if (!track || track.readyState !== "live" || !track.enabled || track.muted) {
    const opening = state.webrtcInitPromise || !state.settings.camera_mode;
    showDeviceStatus("cam", opening ? "Memeriksa" : "Video tidak aktif", opening ? "pending" : "error");
    return;
  }
  const target = (state.settings.webcam_label || "").toLowerCase();
  if (target && !/^kamera #\d+$/.test(target) && !track.label.toLowerCase().includes(target)) {
    showDeviceStatus("cam", "Input lain aktif", "pending");
    return;
  }
  if (video && video.currentTime !== lastVideoTime) {
    lastVideoTime = video.currentTime;
    lastProgressAt = performance.now();
  }
  const moving = video && video.readyState >= 2 && !video.paused && lastVideoTime > 0
    && performance.now() - lastProgressAt < 2000;
  showDeviceStatus("cam", moving ? "Video aktif" : "Menunggu video", moving ? "active" : "pending");
}

let checkingHealth = false;
async function fetchHealth() {
  if (checkingHealth) return;
  checkingHealth = true;
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 6000);
  try {
    const res = await fetch("/api/health", { cache: "no-store", signal: controller.signal });
    if (!res.ok) throw new Error();
    const { camera, printer } = await res.json();
    lastCameraHealth = camera;
    updateCameraStatus();
    showDeviceStatus("prt", printer.message, printer.mode === "SIMULATION" ? "pending" : printer.ok ? "active" : "error");
  } catch (_) {
    lastCameraHealth = null;
    showDeviceStatus("cam", "Status tidak tersedia", "error");
    showDeviceStatus("prt", "Status tidak tersedia", "error");
  } finally {
    clearTimeout(timeout);
    checkingHealth = false;
  }
}

async function loadConfig() {
  const res = await fetch("/api/config");
  const data = await res.json();
  state.settings = data.settings;
  state.frames = data.frames;
  el("appTitle").textContent = state.settings.app_name || "PhotoBox Studio";
  const branch = state.settings.branch_name || "Cabang Utama";
  el("branchSubtitle").textContent = [branch, state.settings.branch_tagline ?? "300 DPI Offline"].filter(Boolean).join(" · ");
  el("heroEyebrow").textContent = state.settings.hero_eyebrow || "Self-Service Photo Studio";
  el("heroTitlePrefix").textContent = state.settings.hero_title || "Studio Foto Instan dengan Hasil";
  el("heroTitleHighlight").textContent = state.settings.hero_highlight || "Cetak 300 DPI.";
  if (state.settings.hero_desc) el("heroDesc").textContent = state.settings.hero_desc;

  const mode = state.settings.trigger_mode || "MANUAL_CLICK";
  const showManual = mode === "MANUAL_CLICK" || mode === "HYBRID";
  const showRfid = mode === "RFID_ONLY" || mode === "HYBRID";

  el("btnStartManual").classList.toggle("hidden", !showManual);
  el("rfidBanner").classList.toggle("hidden", !showRfid);
  el("triggerHint").textContent =
    mode === "RFID_ONLY"
      ? "Sistem dalam mode RFID — tempelkan kartu/token Anda"
      : "Klik tombol MULAI FOTO atau tekan Spasi untuk memulai sesi";

  renderShowcaseFrames();
  renderFramesGrid();

  // Pre-warm webcam stream in background so EOS Webcam Utility stays connected
  // and never flashes its "X" splash screen when a customer starts a session.
  const camMode = (state.settings.camera_mode || "MOCK").toUpperCase();
  if (camMode === "WEBCAM") {
    ensureWebcamStream().catch(() => {});
  } else {
    releaseWebcamStream();
  }
}

function renderShowcaseFrames() {
  const wrap = el("showcaseFrames");
  wrap.innerHTML = "";
  state.frames.slice(0, 3).forEach((f) => {
    const div = document.createElement("div");
    div.className = "showcase-item";
    div.innerHTML = `<img src="/frames/${f.file}" alt=""><div style="font-size:12px;font-weight:700;margin-top:6px;"></div>`;
    div.querySelector("div").textContent = f.name;
    wrap.appendChild(div);
  });
}

function renderFramesGrid() {
  const grid = el("framesGrid");
  grid.innerHTML = "";
  if (!state.selectedFrame && state.frames.length > 0) {
    state.selectedFrame = state.frames[0];
  }
  state.frames.forEach((frame) => {
    const card = document.createElement("div");
    card.className = `frame-card ${state.selectedFrame?.id === frame.id ? "selected" : ""}`;
    card.innerHTML = `
      <img src="/frames/${frame.file}" alt="">
      <div class="frame-name"></div>
      <div class="frame-meta">${frame.layout} • ${frame.slot_count} Foto</div>
    `;
    card.querySelector(".frame-name").textContent = frame.name;
    card.onclick = () => {
      state.selectedFrame = frame;
      renderFramesGrid();
    };
    grid.appendChild(card);
  });
}

async function startSession(method, uid = "") {
  if (state.current !== "STANDBY_SCREEN" || el("exitDialog").open) return;
  el("exitBtn").disabled = true;
  try {
    const res = await fetch("/api/trigger/validate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ method, uid }),
    });
    const data = await res.json();
    if (!res.ok || !data.ok) {
      showToast(data.error || "Gagal memulai sesi");
      return;
    }
    state.sessionId = data.session_id;
    state.capturedPhotos = [];
    state.activeFilter = "original";
    state.copies = Number(state.settings.default_copies || 1);
    await loadConfig();
    if (!state.selectedFrame && state.frames.length > 0) {
      state.selectedFrame = state.frames[0];
    }
    state.sessionDeadline = 0;
    if (state.settings.voucher_required !== false) {
      openVoucherGate();
      return;
    }
    await beginTimedCapture();
  } catch (err) {
    showToast("Koneksi ke server lokal gagal");
  } finally {
    el("exitBtn").disabled = false;
  }
}

function isStreamLive(stream) {
  return Boolean(
    stream &&
      stream.getVideoTracks().some((t) => t.readyState === "live" && t.enabled)
  );
}

function getKeepAliveVideo() {
  if (state.keepAliveVideo) return state.keepAliveVideo;
  const v = document.createElement("video");
  v.autoplay = true;
  v.playsInline = true;
  v.muted = true;
  v.setAttribute("aria-hidden", "true");
  // Must NOT be display:none so Chromium/WebView2 keeps pulling frames from EOS Webcam Utility
  v.style.cssText =
    "position:fixed;left:0;top:0;width:2px;height:2px;opacity:0.001;pointer-events:none;z-index:-1;";
  document.body.appendChild(v);
  state.keepAliveVideo = v;
  return v;
}

function releaseWebcamStream() {
  if (state.webrtcStream) {
    state.webrtcStream.getTracks().forEach((t) => t.stop());
    state.webrtcStream = null;
  }
  state.webrtcCameraKey = "";
  state.webrtcOpenedAt = 0;
  if (state.keepAliveVideo) state.keepAliveVideo.srcObject = null;
  const video = el("liveviewVideo");
  if (video) video.srcObject = null;
}

async function ensureWebcamStream() {
  if (!navigator.mediaDevices?.getUserMedia) return null;
  const targetLabel = (state.settings.webcam_label || "").toLowerCase();
  const targetIdx = Number(state.settings.webcam_index || 0);
  const resolution = state.settings.webcam_resolution;
  const cameraKey = `${targetLabel}|${targetIdx}|${resolution}`;

  if (state.webrtcCameraKey === cameraKey && isStreamLive(state.webrtcStream)) {
    return { stream: state.webrtcStream, freshlyOpened: false };
  }

  if (state.webrtcInitPromise) {
    return await state.webrtcInitPromise;
  }

  state.webrtcInitPromise = (async () => {
    releaseWebcamStream();

    const stream = await openWebcam(targetLabel, targetIdx, resolution);
    state.webrtcStream = stream;
    state.webrtcCameraKey = cameraKey;
    state.webrtcOpenedAt = Date.now();

    // Keep an always-visible (2x2, opacity 0.001) video sink playing so
    // Chromium/WebView2 never suspends EOS Webcam Utility while #screenCapture is hidden.
    const keepAlive = getKeepAliveVideo();
    keepAlive.srcObject = stream;
    keepAlive.play().catch(() => {});

    const video = el("liveviewVideo");
    if (video) {
      video.srcObject = stream;
      video.play().catch(() => {});
    }

    return { stream, freshlyOpened: true };
  })();

  try {
    return await state.webrtcInitPromise;
  } finally {
    state.webrtcInitPromise = null;
  }
}

async function startLiveView() {
  stopLiveView();
  const mode = (state.settings.camera_mode || "MOCK").toUpperCase();
  const video = el("liveviewVideo");
  const img = el("liveviewImg");

  if (mode === "WEBCAM" && navigator.mediaDevices?.getUserMedia) {
    img.classList.add("hidden");
    video.classList.add("hidden");
    try {
      const result = await ensureWebcamStream();
      const stream = result?.stream;
      if (!stream) throw new Error("Stream kamera tidak tersedia");

      if (video.srcObject !== stream) {
        video.srcObject = stream;
      }
      if (video.paused) {
        await video.play();
      }

      // Ensure EOS Webcam Utility has been streaming for at least 4s since cold open
      // so its initial "X" splash frame never appears on screen.
      const elapsed = Date.now() - (state.webrtcOpenedAt || 0);
      if (elapsed < 4000) {
        el("shotProgressBadge").textContent = "Menyiapkan kamera...";
        await wait(4000 - elapsed);
      }

      video.classList.remove("hidden");
      return;
    } catch (err) {
      showToast("Gagal membuka kamera WebRTC, beralih ke server...");
      video.classList.add("hidden");
      img.classList.remove("hidden");
    }
  } else {
    video.classList.add("hidden");
    img.classList.remove("hidden");
  }

  const refresh = () => {
    if (state.current !== "CAPTURE_SESSION") return;
    img.src = `/api/camera/liveview?t=${Date.now()}`;
  };
  refresh();
  state.liveviewTimer = setInterval(refresh, 280);
}

function stopLiveView() {
  if (state.liveviewTimer) {
    clearInterval(state.liveviewTimer);
    state.liveviewTimer = null;
  }
  // Keep state.webrtcStream and video.srcObject attached & active between sessions
  // so EOS Webcam Utility never suspends or flashes its "X" splash screen.
}

async function captureFrame(sessionId, shotIndex) {
  const mode = (state.settings.camera_mode || "MOCK").toUpperCase();
  const video = el("liveviewVideo");
  if (mode === "WEBCAM" && state.webrtcStream && video.videoWidth > 0) {
    const blob = await webcamJpeg(video, state.settings.webcam_jpeg_quality);
    const fd = new FormData();
    fd.append("file", blob, `shot_${shotIndex}.jpg`);
    fd.append("session_id", sessionId);
    fd.append("shot_index", String(shotIndex));
    const res = await fetch("/api/camera/upload", { method: "POST", body: fd });
    return await res.json();
  }

  const res = await fetch("/api/camera/capture", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ session_id: sessionId, shot_index: shotIndex }),
  });
  return await res.json();
}

const wait = (ms) => new Promise((r) => setTimeout(r, ms));

function capturePlan() {
  const maxFrameSlots = Math.max(...state.frames.map((f) => Number(f.slot_count || 3)), 3);
  const totalShots = maxFrameSlots + Number(state.settings.extra_shots || 2);
  const countdownSec = Number(state.settings.countdown_seconds || 3);
  return { totalShots, countdownSec };
}

async function showPhotoReady() {
  const { totalShots, countdownSec } = capturePlan();
  el("readyStudioName").textContent = el("appTitle").textContent;
  el("readyShots").textContent = totalShots + " foto";
  el("readyCountdown").textContent = countdownSec + " detik tiap pose";
  switchScreen("PHOTO_READY");

  // Share the existing warm stream without taking a photo or opening another camera.
  if (state.settings.camera_mode !== "WEBCAM") return;
  const video = el("readyVideo");
  try {
    await state.webrtcInitPromise;
    if (state.current !== "PHOTO_READY" || !isStreamLive(state.webrtcStream)) return;
    video.srcObject = state.webrtcStream;
    await video.play();
  } catch (_) {
    video.srcObject = null;
  }
}

async function beginTimedCapture() {
  state.sessionDeadline = Date.now() + Number(state.settings.auto_proceed_seconds || 120) * 1000;
  await runCaptureSession();
}

async function runCaptureSession() {
  if (!state.selectedFrame && state.frames.length > 0) {
    state.selectedFrame = state.frames[0];
  }
  if (!state.selectedFrame) return;
  switchScreen("CAPTURE_SESSION");
  await startLiveView();

  const { totalShots, countdownSec } = capturePlan();
  state.capturedPhotos = [];

  for (let i = 1; i <= totalShots; i++) {
    el("shotProgressBadge").textContent = `Foto ${i} dari ${totalShots}`;
    el("countdownOverlay").classList.remove("hidden");

    for (let sec = countdownSec; sec >= 1; sec--) {
      el("countdownNumber").textContent = String(sec);
      playSound("beep.wav");
      await wait(1000);
    }

    el("countdownOverlay").classList.add("hidden");
    el("flashOverlay").classList.add("active");
    playSound("shutter.wav");
    setTimeout(() => el("flashOverlay").classList.remove("active"), 160);

    try {
      const data = await captureFrame(state.sessionId, i);
      if (data.ok) {
        state.capturedPhotos.push({ filename: data.filename, originalUrl: data.url, previewUrl: data.url });
        el("shotPreviewImg").src = data.url;
        el("shotPreviewOverlay").classList.remove("hidden");
        await wait(1400);
        el("shotPreviewOverlay").classList.add("hidden");
      } else {
        showToast(data.error || "Gagal memotret");
      }
    } catch (_) {
      showToast("Error koneksi kamera");
    }
  }

  stopLiveView();
  enterPhotoEdit();
}

async function enterPhotoEdit() {
  await loadConfig();
  if (!state.selectedFrame && state.frames.length > 0) {
    state.selectedFrame = state.frames[0];
  } else if (state.selectedFrame) {
    const fresh = state.frames.find((f) => f.id === state.selectedFrame.id);
    if (fresh) state.selectedFrame = fresh;
  }

  const slots = state.selectedFrame.slot_count;
  state.slotAssignments = state.capturedPhotos.slice(0, slots).map((p) => p.filename);
  while (state.slotAssignments.length < slots) {
    state.slotAssignments.push(null);
  }

  document.querySelectorAll("#filterRow .chip").forEach((c) => {
    c.classList.toggle("active", c.dataset.filter === state.activeFilter);
  });
  document.querySelectorAll("#copiesRow .chip").forEach((c) => {
    c.classList.toggle("active", Number(c.dataset.copies) === state.copies);
  });

  renderEditorFramesGrid();
  renderFramePreview();
  renderGallery();
  switchScreen("PHOTO_SELECTION_EDIT");
  startEditTimer();
}

function renderEditorFramesGrid() {
  const grid = el("editorFramesGrid");
  grid.replaceChildren();
  state.frames.forEach((frame, index) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "editor-frame-card";
    btn.setAttribute("aria-pressed", state.selectedFrame?.id === frame.id);

    const image = new Image();
    image.src = '/frames/' + frame.file;
    image.alt = "";
    const name = document.createElement("span");
    name.className = "editor-frame-name";
    // Keep the original admin name and print metadata intact.
    const label = (frame.name || "").replace(/\s*\(\d+\s*pose\)$/i, "").trim();
    name.textContent = !label || /^Gemini_Generated_Image_/i.test(label)
      ? 'Bingkai ' + String(index + 1).padStart(2, "0")
      : label;
    const count = document.createElement("small");
    count.textContent = frame.slot_count + " foto";
    btn.append(image, name, count);
    btn.onclick = () => selectFrameInEditor(frame);
    grid.appendChild(btn);
  });
}

function selectFrameInEditor(frame) {
  state.selectedFrame = frame;
  const targetSlots = frame.slot_count;
  const current = state.slotAssignments.filter(Boolean);
  const next = current.slice(0, targetSlots);
  for (let i = next.length; i < targetSlots; i++) {
    const fallback = state.capturedPhotos[i % Math.max(1, state.capturedPhotos.length)];
    next.push(fallback ? fallback.filename : null);
  }
  state.slotAssignments = next;
  Array.from(el("editorFramesGrid").children).forEach((button, index) => {
    button.setAttribute("aria-pressed", state.frames[index].id === frame.id);
  });
  renderFramePreview();
  renderGallery();
}

function startEditTimer() {
  clearInterval(state.editTimer);
  const getRemaining = () => Math.max(0, Math.ceil((state.sessionDeadline - Date.now()) / 1000));

  const tick = () => {
    if (state.current !== "PHOTO_SELECTION_EDIT") {
      clearInterval(state.editTimer);
      return;
    }
    const remaining = getRemaining();
    el("editTimerText").textContent = String(remaining);
    if (remaining <= 0) {
      clearInterval(state.editTimer);
      autoFillSlots();
      submitPrint();
    }
  };

  tick();
  state.editTimer = setInterval(tick, 1000);
}

function renderFramePreview() {
  const f = state.selectedFrame;
  const wrap = el("frameCanvasWrap");
  const targetHeight = 420;
  const scale = targetHeight / f.height;
  const targetWidth = Math.round(f.width * scale);

  wrap.style.width = `${targetWidth}px`;
  wrap.style.height = `${targetHeight}px`;
  wrap.innerHTML = "";

  f.slots.forEach((slot, idx) => {
    const box = document.createElement("div");
    box.className = "slot-box";
    box.style.left = `${slot.x * scale}px`;
    box.style.top = `${slot.y * scale}px`;
    box.style.width = `${slot.w * scale}px`;
    box.style.height = `${slot.h * scale}px`;

    const fname = state.slotAssignments[idx];
    const photoObj = state.capturedPhotos.find((p) => p.filename === fname);
    if (photoObj) {
      box.innerHTML = `<img src="${photoObj.previewUrl}" alt="Slot ${idx + 1}">`;
    } else {
      box.innerHTML = `<div class="slot-placeholder">Slot #${idx + 1}</div>`;
    }
    box.onclick = () => {
      state.slotAssignments[idx] = null;
      renderFramePreview();
      renderGallery();
    };
    wrap.appendChild(box);
  });

  const overlay = document.createElement("img");
  overlay.className = "frame-overlay-png";
  overlay.src = `/frames/${f.file}`;
  wrap.appendChild(overlay);
}

function renderGallery() {
  const grid = el("galleryGrid");
  el("capturedCount").textContent = String(state.capturedPhotos.length);
  grid.innerHTML = "";

  state.capturedPhotos.forEach((photo) => {
    const slotIdx = state.slotAssignments.indexOf(photo.filename);
    const item = document.createElement("div");
    item.className = `thumb-item ${slotIdx !== -1 ? "used" : ""}`;
    item.innerHTML = `
      <img src="${photo.previewUrl}" alt="${photo.filename}">
      ${slotIdx !== -1 ? `<span class="thumb-badge">Slot ${slotIdx + 1}</span>` : ""}
    `;
    item.onclick = () => {
      const emptyIdx = state.slotAssignments.indexOf(null);
      if (emptyIdx !== -1) {
        state.slotAssignments[emptyIdx] = photo.filename;
      } else {
        state.slotAssignments[state.slotAssignments.length - 1] = photo.filename;
      }
      renderFramePreview();
      renderGallery();
    };
    grid.appendChild(item);
  });
}

function autoFillSlots() {
  state.slotAssignments = state.slotAssignments.map((val, idx) => {
    if (val) return val;
    const fallback = state.capturedPhotos[idx % state.capturedPhotos.length];
    return fallback ? fallback.filename : null;
  });
}

async function applyFilterPreview(filterName) {
  state.activeFilter = filterName;
  await Promise.all(
    state.capturedPhotos.map(async (p) => {
      try {
        const res = await fetch("/api/preview/filter", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ filename: p.filename, filter: filterName }),
        });
        const data = await res.json();
        if (data.ok) p.previewUrl = data.url;
      } catch (_) {}
    })
  );
  renderFramePreview();
  renderGallery();
}

async function submitPrint() {
  clearInterval(state.editTimer);
  autoFillSlots();
  const photos = state.slotAssignments.filter(Boolean);
  if (photos.length === 0) {
    showToast("Tidak ada foto untuk dicetak");
    return;
  }

  switchScreen("PROCESSING_PRINT");
  el("printSpinner").classList.remove("hidden");
  el("finalOutputImg").classList.add("hidden");
  el("qrBox").classList.add("hidden");
  el("qrImg").classList.add("hidden");
  el("qrStatusText").textContent = "Menyiapkan QR Code Google Drive...";
  el("printStatusTitle").textContent = "Sedang Memproses & Mencetak Fotomu...";
  el("printSessionLabel").textContent = `Sesi: ${state.sessionId}`;
  el("resetCountdownLabel").textContent = "";

  try {
    const res = await fetch("/api/print", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        session_id: state.sessionId,
        frame_id: state.selectedFrame.id,
        photos,
        filter: state.activeFilter,
        copies: state.copies,
      }),
    });
    const data = await res.json();
    if (!data.ok) throw new Error(data.error || "Gagal mencetak");

    playSound("success.wav");
    el("printSpinner").classList.add("hidden");
    el("printStatusTitle").textContent =
      data.print.status === "simulated" ? "Selesai! (Simulasi Cetak Tersimpan)" : "Foto Sedang Dicetak!";
    el("finalOutputImg").src = data.output_url;
    el("finalOutputImg").classList.remove("hidden");

    if (data.gdrive_started) {
      el("qrBox").classList.remove("hidden");
      pollSessionQr(state.sessionId);
    }
  } catch (err) {
    el("printSpinner").classList.add("hidden");
    el("printStatusTitle").textContent = "Terjadi Kendala Cetak";
    showToast(err.message);
  }

  let resetSec = Number(state.settings.print_reset_seconds || 20);
  el("resetCountdownLabel").textContent = `Kembali ke layar awal dalam ${resetSec} detik...`;
  clearInterval(state._resetTimer);
  state._resetTimer = setInterval(() => {
    resetSec -= 1;
    el("resetCountdownLabel").textContent = `Kembali ke layar awal dalam ${resetSec} detik...`;
    if (resetSec <= 0) {
      clearInterval(state._resetTimer);
      switchScreen("STANDBY_SCREEN");
      fetchHealth();
    }
  }, 1000);
}

function pollSessionQr(sessionId) {
  const qrTimer = setInterval(async () => {
    if (state.current !== "PROCESSING_PRINT" || state.sessionId !== sessionId) {
      clearInterval(qrTimer);
      return;
    }
    try {
      const res = await fetch(`/api/session/${encodeURIComponent(sessionId)}/qr`);
      const qdata = await res.json();
      if (qdata.ready && qdata.qr_url) {
        clearInterval(qrTimer);
        el("qrImg").src = `${qdata.qr_url}?t=${Date.now()}`;
        el("qrImg").classList.remove("hidden");
        el("qrStatusText").textContent = "Scan QR Code untuk Download Foto HD";
      } else if (qdata.error) {
        clearInterval(qrTimer);
        el("qrStatusText").textContent = "Upload Drive gagal (offline)";
      }
    } catch (_) {}
  }, 1200);
}

/* Exit is available only between customer sessions. */
const exitDialog = el("exitDialog");
const exitPin = el("pinInput");

el("exitBtn").onclick = () => {
  if (state.current !== "STANDBY_SCREEN") return;
  renderPinKeyboard();
  exitDialog.showModal();
};
el("cancelExit").onclick = () => exitDialog.close();
exitDialog.oncancel = (event) => {
  if (el("confirmExit").disabled) event.preventDefault();
};
exitDialog.onclose = () => {
  exitPin.value = "";
  el("pinError").textContent = "";
};
exitPin.oninput = () => { el("pinError").textContent = ""; };
exitPin.onkeydown = (event) => {
  if (event.key === "Enter" && !event.repeat) {
    event.preventDefault();
    el("confirmExit").click();
  }
};

el("confirmExit").onclick = async () => {
  if (!exitDialog.open) return;
  const pin = exitPin.value.trim();
  exitPin.value = "";
  exitPin.focus();
  if (!pin) {
    el("pinError").textContent = "Masukkan PIN Admin.";
    return;
  }
  el("confirmExit").disabled = el("cancelExit").disabled = true;
  try {
    if (window.pywebview?.api?.exit_app) {
      if (await window.pywebview.api.exit_app(pin)) return;
    } else {
      const response = await fetch("/api/admin/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ pin }),
      });
      if (response.ok && (await response.json()).ok) {
        window.close();
        el("pinError").textContent = "PIN benar. Jika tab masih terbuka, tutup tab ini secara manual.";
        return;
      }
      if (response.status !== 401) throw new Error();
    }
    el("pinError").textContent = "PIN Admin salah. Coba lagi.";
  } catch (_) {
    el("pinError").textContent = "Gagal menutup aplikasi. Coba lagi.";
  } finally {
    el("confirmExit").disabled = el("cancelExit").disabled = false;
  }
};

/* Global Keyboard & USB RFID HID Listener */
document.addEventListener("keydown", (e) => {
  if (state.current !== "STANDBY_SCREEN" || el("exitDialog").open) return;

  // Admin shortcut: Ctrl + Shift + A (hanya aktif di dashboard awal)
  if (e.ctrlKey && e.shiftKey && e.key.toUpperCase() === "A") {
    e.preventDefault();
    window.location.href = "/admin";
    return;
  }

  // Manual spacebar/F2 trigger
  if (e.code === "Space" || e.code === "F2") {
    const mode = state.settings.trigger_mode || "MANUAL_CLICK";
    if (mode === "MANUAL_CLICK" || mode === "HYBRID") {
      e.preventDefault();
      startSession("MANUAL");
      return;
    }
  }

  // Fast HID RFID reader listener (< 80ms between characters)
  const now = performance.now();
  if (now - state.rfidLastKeyTime > 85) {
    state.rfidBuffer = "";
  }
  state.rfidLastKeyTime = now;

  if (e.key === "Enter") {
    const uid = state.rfidBuffer.trim();
    state.rfidBuffer = "";
    if (uid.length >= 4 && now - state.lastRfidSubmit > 1500) {
      state.lastRfidSubmit = now;
      startSession("RFID", uid);
    }
  } else if (e.key.length === 1) {
    state.rfidBuffer += e.key;
  }
});

function openVoucherGate() {
  el("voucherInput").value = "";
  el("voucherError").textContent = "";
  renderTouchKeyboard();
  switchScreen("VOUCHER_GATE");
  setTimeout(() => el("voucherInput").focus(), 80);
}

function renderTouchKeyboard() {
  const container = el("touchKeyboard");
  if (!container || container.childElementCount > 0) return;
  const rows = [
    ["1", "2", "3", "4", "5", "6", "7", "8", "9", "0"],
    ["Q", "W", "E", "R", "T", "Y", "U", "I", "O", "P"],
    ["A", "S", "D", "F", "G", "H", "J", "K", "L", "#"],
    ["Z", "X", "C", "V", "B", "N", "M", "-", "⌫", "Clear"],
  ];
  rows.forEach((row) => {
    const rowDiv = document.createElement("div");
    rowDiv.className = "kb-row";
    row.forEach((key) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `kb-key ${key === "⌫" || key === "Clear" ? "wide" : ""}`;
      btn.textContent = key;
      btn.onclick = () => {
        const inp = el("voucherInput");
        el("voucherError").textContent = "";
        if (key === "⌫") {
          inp.value = inp.value.slice(0, -1);
        } else if (key === "Clear") {
          inp.value = "";
        } else {
          inp.value += key;
        }
        inp.focus();
      };
      rowDiv.appendChild(btn);
    });
    container.appendChild(rowDiv);
  });
}

async function submitVoucherCode() {
  if (state.current !== "VOUCHER_GATE" || el("btnSubmitVoucher").disabled) return;
  const code = el("voucherInput").value.trim();
  if (!code) {
    el("voucherError").textContent = "Masukkan kode voucher terlebih dahulu.";
    return;
  }
  el("voucherError").textContent = "";
  el("btnSubmitVoucher").disabled = true;
  el("btnCancelVoucher").disabled = true;
  try {
    const res = await fetch("/api/voucher/validate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code, session_id: state.sessionId }),
    });
    const data = await res.json();
    if (!res.ok || !data.ok) {
      el("voucherError").textContent = data.error || "Kode voucher tidak valid.";
      return;
    }
    el("voucherInput").value = "";
    showPhotoReady();
  } catch (_) {
    el("voucherError").textContent = "Gagal menghubungi server lokal.";
  } finally {
    el("btnSubmitVoucher").disabled = false;
    el("btnCancelVoucher").disabled = false;
  }
}

/* UI Event Bindings */
el("btnReadyStart").onclick = () => {
  if (state.current !== "PHOTO_READY") return;
  if (!state.frames.length) return showToast("Bingkai belum tersedia. Hubungi petugas.");
  el("readyVideo").srcObject = null;
  beginTimedCapture();
};
el("btnStartManual").onclick = () => startSession("MANUAL");
el("btnCancelVoucher").onclick = () => switchScreen("STANDBY_SCREEN");
el("btnSubmitVoucher").onclick = () => submitVoucherCode();
el("voucherInput").addEventListener("keydown", (e) => {
  if (e.key === "Enter") {
    e.preventDefault();
    submitVoucherCode();
  }
});
el("btnBackToStandby").onclick = () => switchScreen("STANDBY_SCREEN");
el("btnConfirmFrame").onclick = () => runCaptureSession();
el("btnBackFromEdit").onclick = () => {
  clearInterval(state.editTimer);
  stopLiveView();
  switchScreen("STANDBY_SCREEN");
};
el("btnRetakeSession").onclick = () => {
  clearInterval(state.editTimer);
  runCaptureSession();
};
el("btnAutoFill").onclick = () => {
  autoFillSlots();
  renderFramePreview();
  renderGallery();
};
el("btnDoneToStandby").onclick = () => {
  clearInterval(state._resetTimer);
  switchScreen("STANDBY_SCREEN");
  fetchHealth();
};
el("btnPrintNow").onclick = () => submitPrint();
el("adminBtn").onclick = () => (window.location.href = "/admin");

document.querySelectorAll("#filterRow .chip").forEach((btn) => {
  btn.onclick = () => {
    document.querySelectorAll("#filterRow .chip").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    applyFilterPreview(btn.dataset.filter);
  };
});

document.querySelectorAll("#copiesRow .chip").forEach((btn) => {
  btn.onclick = () => {
    document.querySelectorAll("#copiesRow .chip").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    state.copies = Number(btn.dataset.copies || 1);
  };
});

window.addEventListener("pagehide", releaseWebcamStream);
window.addEventListener("beforeunload", releaseWebcamStream);

/* Init */
loadConfig();
fetchHealth();
setInterval(fetchHealth, 5000);
setInterval(() => {
  if (lastCameraHealth?.mode === "WEBCAM") updateCameraStatus();
}, 1000);
