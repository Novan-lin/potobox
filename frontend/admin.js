const el = (id) => document.getElementById(id);

let builderImgSize = { w: 600, h: 1800 };
let builderSlots = [
  { x: 50, y: 140, w: 500, h: 420 },
  { x: 50, y: 590, w: 500, h: 420 },
  { x: 50, y: 1040, w: 500, h: 420 },
];

function showToast(msg) {
  const t = el("toast");
  t.textContent = msg;
  t.classList.remove("hidden");
  clearTimeout(t._timer);
  t._timer = setTimeout(() => t.classList.add("hidden"), 2800);
}

/* Tab switching */
document.querySelectorAll(".tab-btn").forEach((btn) => {
  btn.onclick = () => {
    document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".tab-panel").forEach((p) => p.classList.add("hidden"));
    btn.classList.add("active");
    el(btn.dataset.tab).classList.remove("hidden");
    if (btn.dataset.tab === "tabDevices") monitorDevices();
    if (btn.dataset.tab === "tabStudio") loadStudio();
    if (btn.dataset.tab === "tabHistory") loadHistory();
  };
});

async function login() {
  const pin = el("pinInput").value.trim();
  const res = await fetch("/api/admin/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ pin, studio: true }),
  });
  if (!res.ok) {
    el("pinError").textContent = "PIN Admin salah";
    el("pinInput").select();
    return;
  }
  el("pinInput").value = "";
  el("pinGate").classList.add("hidden");
  el("adminDashboard").classList.remove("hidden");
  monitorDevices();
  loadStudio();
  await Promise.all([loadDevices(), loadHistory(), loadAdminData(), loadRfidCards(), loadVouchers()]);
}

/* 1. Devices & Ports */
// Poll the configured devices only. Full USB scans and dropdowns remain manual.
let pollingDevices = false;
async function monitorDevices() {
  if (pollingDevices || document.hidden || el("adminDashboard").classList.contains("hidden")
      || el("tabDevices").classList.contains("hidden")) return;
  pollingDevices = true;
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 6000);
  const display = (id, label, info) => {
    const node = el(id);
    node.textContent = label + " · " + (info?.message || "Status tidak tersedia");
    node.className = info?.ok && info.mode === "WINDOWS" ? "badge-ok" : "badge-warn";
  };
  try {
    const res = await fetch("/api/health", { cache: "no-store", signal: controller.signal });
    if (!res.ok) throw new Error();
    const { camera, printer } = await res.json();
    display("liveCamera", "Kamera", camera);
    display("livePrinter", "Printer", printer);
  } catch (_) {
    display("liveCamera", "Kamera");
    display("livePrinter", "Printer");
  } finally {
    el("healthTime").textContent = "Diperiksa " + new Date().toLocaleTimeString("id-ID");
    clearTimeout(timeout);
    pollingDevices = false;
  }
}
setInterval(monitorDevices, 5000);

async function loadDevices() {
  const res = await fetch("/api/admin/devices");
  const data = await res.json();

  const cam = data.cameras || {};
  const svc = cam.service || {};
  el("camServiceSummary").innerHTML = `
    <span class="${svc.ok ? "badge-ok" : "badge-warn"}">
      Mode ${cam.mode || "MOCK"} — ${svc.message || "-"}
    </span>
  `;

  const camBody = el("usbCamerasBody");
  const usbList = cam.usb_devices || [];
  camBody.innerHTML = usbList.length
    ? usbList.map((d) => `<tr><td>${d.name}</td><td>${d.class}</td><td><span class="${d.status === "OK" ? "badge-ok" : "badge-warn"}">${d.status}</span></td></tr>`).join("")
    : `<tr><td colspan="3" style="color:var(--ink-muted);">Tidak ada kamera USB/WPD terdeteksi (gunakan Mode MOCK atau colokkan DSLR via USB)</td></tr>`;

  const prtBody = el("printersBody");
  const prtList = data.printers || [];
  prtBody.innerHTML = prtList.length
    ? prtList.map((p) => `<tr><td>${p.name}</td><td><code>${p.port}</code></td><td><span class="${p.ok ? "badge-ok" : "badge-warn"}">${p.status}</span></td></tr>`).join("")
    : `<tr><td colspan="3" style="color:var(--ink-muted);">Tidak ada printer terpasang di Windows</td></tr>`;

  // Sinkronkan juga dropdown Target Printer di tab Pengaturan
  const prtSelect = el("cfgPrinterName");
  if (prtSelect) {
    const prevVal = prtSelect.value;
    const names = ["SIMULATION", ...prtList.map((p) => p.name).filter(Boolean)];
    fillPrinters(names, prevVal);
  }

  const serBody = el("serialPortsBody");
  const serList = data.serial_ports || [];
  serBody.innerHTML = serList.length
    ? serList.map((s) => `<tr><td><code>${s.port}</code></td><td>${s.name}</td><td><span class="badge-ok">${s.status}</span></td></tr>`).join("")
    : `<tr><td colspan="3" style="color:var(--ink-muted);">Tidak ada port COM aktif</td></tr>`;
}

/* 2. Photo Trail & History */
let historyIds = [];
let historyRequest = 0;
async function loadHistory() {
  const request = ++historyRequest;
  const res = await fetch("/api/admin/history");
  const data = await res.json();
  if (request !== historyRequest) return;
  const grid = el("historyGrid");
  const sessions = data.sessions || [];
  historyIds = sessions.map(s => s.session_id);
  el("btnClearHistory").disabled = !sessions.length;
  if (!sessions.length) {
    grid.innerHTML = `<div class="card-subtle" style="grid-column:1/-1;color:var(--ink-muted);">Belum ada jejak sesi foto yang tersimpan.</div>`;
    return;
  }

  grid.innerHTML = "";
  sessions.forEach((s) => {
    const card = document.createElement("div");
    card.className = "history-card";
    const dt = new Date(s.timestamp).toLocaleString("id-ID", { dateStyle: "short", timeStyle: "short" });
    const rawThumbs = (s.raw_photos || []).slice(0, 4).map((r) => `<img src="/captures/${r}" alt="${r}">`).join("");
    card.innerHTML = `
      <img class="history-thumb" src="/outputs/${s.output_file}" alt="${s.output_file}">
      <div style="flex:1; min-width:0;">
        <div style="font-size:13.5px; font-weight:700;">${s.session_id}</div>
        <div style="font-size:12px; color:var(--ink-muted);">${dt} · ${s.trigger_method} · ${s.filter}</div>
        <div class="history-frame-name" style="font-size:12px; color:var(--green-700); font-weight:600; margin-top:2px;"></div>
        <small class="photo-sizes"></small>
        <div class="raw-strip">${rawThumbs}</div>
        <div style="display:flex; gap:6px; margin-top:6px; flex-wrap:wrap;">
          <button class="btn btn-secondary btn-sm btn-reprint-item">Reprint</button>
          ${s.gdrive_url ? `<a href="${s.gdrive_url}" target="_blank" class="btn btn-secondary btn-sm" style="text-decoration:none;">Buka Drive</a>` : ""}
          <button class="btn btn-danger btn-sm btn-del-item">Hapus</button>
        </div>
      </div>
    `;
    card.querySelector(".history-frame-name").textContent = s.frame_name + " (" + s.copies + "x)";
    for (const file of s.motion || []) {
      const link = document.createElement("a");
      link.className = "btn btn-secondary btn-sm";
      link.href = "/outputs/" + encodeURIComponent(file);
      link.download = file;
      link.textContent = file.endsWith(".gif") ? "Unduh GIF" : "Unduh MP4";
      card.querySelector(".btn-del-item").before(link);
    }
    const photo = card.querySelector(".raw-strip img");
    const print = card.querySelector(".history-thumb");
    const updateSizes = () => {
      const sizes = [];
      if (s.motion_mode === "off") sizes.push("Animasi nonaktif");
      else if (s.motion_mode && new Set(s.raw_photos).size < 2) sizes.push("Animasi perlu dua pose berbeda");
      else if (s.motion_failed) sizes.push("Sebagian animasi gagal dibuat");
      else if (s.motion_mode && !s.motion) sizes.push("Animasi belum tersedia");
      if (s.drive_motion?.length) sizes.push("Di Drive · " + s.drive_motion.join(" + "));
      if (photo?.naturalWidth) sizes.push("Foto 1 · " + photo.naturalWidth + " × " + photo.naturalHeight);
      if (print.naturalWidth) sizes.push("Cetak · " + print.naturalWidth + " × " + print.naturalHeight);
      if (s.drive_size) sizes.push("Drive · " + s.drive_size.join(" × "));
      else if (s.gdrive_status === "ready") sizes.push("Drive · Sama dengan cetak");
      const status = {missing: "Foto sumber tidak ditemukan", queued: "Drive dalam antrean", retrying: "Drive menunggu unggah ulang",
        not_connected: "Hubungkan ulang Drive", expired: "Antrean Drive kedaluwarsa"};
      if (status[s.gdrive_status]) sizes.push(status[s.gdrive_status]);
      card.querySelector(".photo-sizes").textContent = sizes.join(" / ");
    };
    photo?.addEventListener("load", updateSizes);
    print.addEventListener("load", updateSizes);
    updateSizes();
    card.querySelector(".btn-reprint-item").onclick = async () => {
      const r = await fetch("/api/admin/reprint", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ output_file: s.output_file }),
      });
      const resData = await r.json();
      showToast(resData.ok ? `Reprint ${s.output_file} diproses` : resData.error);
    };
    card.querySelector(".btn-del-item").onclick = async () => {
      await fetch(`/api/admin/history/${encodeURIComponent(s.session_id)}`, { method: "DELETE" });
      showToast(`Sesi ${s.session_id} dihapus`);
      loadHistory();
    };
    grid.appendChild(card);
  });
}

const clearDialog = el("clearHistoryDialog");
let confirmedIds = [];
el("btnClearHistory").onclick = () => {
  if (!historyIds.length) return;
  confirmedIds = historyIds.slice();
  el("clearHistoryCount").textContent = confirmedIds.length;
  clearDialog.showModal();
};
el("cancelClearHistory").onclick = () => clearDialog.close();
clearDialog.oncancel = event => {
  if (el("confirmClearHistory").disabled) event.preventDefault();
};
el("confirmClearHistory").onclick = async () => {
  el("confirmClearHistory").disabled = el("cancelClearHistory").disabled = true;
  try {
    const res = await fetch("/api/admin/history", {
      method: "DELETE", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ confirm: true, ids: confirmedIds }),
    });
    const data = await res.json();
    clearDialog.close();
    showToast(data.ok ? data.deleted + " catatan riwayat dihapus." : data.error);
    await loadHistory();
  } catch (_) {
    clearDialog.close();
    showToast("Periksa koneksi dan muat ulang riwayat.");
  } finally {
    el("confirmClearHistory").disabled = el("cancelClearHistory").disabled = false;
  }
};

/* 3. Custom Frame Builder */
function applyFramePreset(preset, w, h) {
  if (preset === "1x3") {
    builderSlots = [
      { x: Math.round(w * 0.08), y: Math.round(h * 0.08), w: Math.round(w * 0.84), h: Math.round(h * 0.23) },
      { x: Math.round(w * 0.08), y: Math.round(h * 0.33), w: Math.round(w * 0.84), h: Math.round(h * 0.23) },
      { x: Math.round(w * 0.08), y: Math.round(h * 0.58), w: Math.round(w * 0.84), h: Math.round(h * 0.23) },
    ];
  } else if (preset === "1x4") {
    builderSlots = [0, 1, 2, 3].map((i) => ({
      x: Math.round(w * 0.09),
      y: Math.round(h * (0.06 + i * 0.205)),
      w: Math.round(w * 0.82),
      h: Math.round(h * 0.19),
    }));
  } else if (preset === "2x2") {
    const sw = Math.round(w * 0.42);
    const sh = Math.round(h * 0.36);
    builderSlots = [
      { x: Math.round(w * 0.06), y: Math.round(h * 0.1), w: sw, h: sh },
      { x: Math.round(w * 0.52), y: Math.round(h * 0.1), w: sw, h: sh },
      { x: Math.round(w * 0.06), y: Math.round(h * 0.49), w: sw, h: sh },
      { x: Math.round(w * 0.52), y: Math.round(h * 0.49), w: sw, h: sh },
    ];
  }
  renderSlotRows();
  renderBuilderPreview();
}

function renderSlotRows() {
  const container = el("slotRowsContainer");
  container.innerHTML = "";
  builderSlots.forEach((s, idx) => {
    const row = document.createElement("div");
    row.className = "slot-row";
    row.innerHTML = `
      <span style="font-size:12px;font-weight:700;color:var(--green-700);">#${idx + 1}</span>
      <input type="number" value="${s.x}" data-k="x" title="X">
      <input type="number" value="${s.y}" data-k="y" title="Y">
      <input type="number" value="${s.w}" data-k="w" title="Width">
      <input type="number" value="${s.h}" data-k="h" title="Height">
    `;
    row.querySelectorAll("input").forEach((inp) => {
      inp.oninput = () => {
        builderSlots[idx][inp.dataset.k] = Number(inp.value || 0);
        renderBuilderPreview();
      };
    });
    container.appendChild(row);
  });
}

let proofTimer;
let proofRequest;
let currentProof;
let activeFrameId;
let renameId;

function draftForm(file) {
  const fd = new FormData();
  fd.append("file", file);
  fd.append("name", el("frameNameInput").value.trim() || file.name);
  fd.append("slots", JSON.stringify(builderSlots));
  fd.append("auto_cutout", String(el("frameAutoCutout").checked));
  return fd;
}

function renderBuilderPreview(frame = null, detecting = false) {
  clearTimeout(proofTimer);
  proofRequest?.abort();
  currentProof = null;
  activeFrameId = frame?.id;
  el("testFrame").disabled = true;
  el("proofImage").classList.add("hidden");
  el("paperLabel").classList.remove("hidden");
  el("proofQuality").classList.add("hidden");
  el("proofSize").textContent = "";
  el("proofMargins").textContent = "";
  el("proofLayout").textContent = "Kertas foto 4R";
  const file = el("frameFileInput").files[0];
  el("backToDraft").classList.toggle("hidden", !frame || !file);
  if (!frame && !file) {
    el("proofTitle").textContent = "Pilih file baru atau ketuk Preview 4R pada bingkai aktif.";
    return;
  }
  if (detecting) {
    el("proofTitle").textContent = "Mendeteksi slot…";
    return;
  }
  const fd = frame ? new FormData() : draftForm(file);
  if (frame) fd.append("frame_id", frame.id);
  const title = frame ? frame.name : "Draf · " + file.name;
  el("proofTitle").textContent = "Menyiapkan pratinjau…";
  proofRequest = new AbortController();
  const { signal } = proofRequest;
  proofTimer = setTimeout(async () => {
    try {
      const res = await fetch("/api/admin/frames/preview", { method: "POST", body: fd, signal });
      const data = await res.json();
      if (signal.aborted) return;
      if (!data.ok) throw new Error(data.error);
      el("proofTitle").textContent = title;
      el("proofImage").src = "data:image/jpeg;base64," + data.image;
      el("proofImage").classList.remove("hidden");
      el("paperLabel").classList.add("hidden");
      el("proofLayout").textContent = data.doubled ? "2 strip · Garis potong tengah" : "1 bingkai per lembar";
      el("proofSize").textContent = data.width + " × " + data.height + " px";
      const [horizontal, vertical] = data.margin_mm;
      el("proofMargins").textContent = "Margin kiri–kanan " + horizontal + " mm · atas–bawah " + vertical + " mm";
      const [label, style] = data.ppi >= 300 ? ["Sangat baik", "badge-ok"]
        : data.ppi >= 200 ? ["Cukup", "badge-warn"] : ["Rendah", "quality-low"];
      el("proofQuality").className = style;
      el("proofQuality").textContent = label + " · " + data.ppi + " PPI";
      currentProof = fd;
      el("testFrame").disabled = el("confirmTest").disabled;
    } catch (error) {
      if (!signal.aborted) el("proofTitle").textContent = error.message || "Gagal memuat pratinjau.";
    }
  }, frame ? 0 : 250);
}

el("backToDraft").onclick = () => renderBuilderPreview();
el("frameAutoCutout").onchange = () => renderBuilderPreview();
el("testFrame").onclick = () => {
  if (!currentProof) return;
  el("testDescription").textContent = el("proofTitle").textContent;
  el("testFrameDialog").showModal();
};
el("cancelTest").onclick = () => el("testFrameDialog").close();
el("confirmTest").onclick = async () => {
  if (!currentProof) return;
  const button = el("confirmTest");
  button.disabled = true;
  currentProof.set("confirm", "true");
  el("testFrameDialog").close();
  el("testFrame").disabled = true;
  try {
    const res = await fetch("/api/admin/frames/test-print", { method: "POST", body: currentProof });
    const data = await res.json();
    if (!data.ok) throw new Error(data.error);
    showToast(data.status === "printed" ? "Tes 4R dikirim ke printer" : "Mode simulasi · Tidak ada kertas yang dicetak");
  } catch (error) {
    showToast(error.message || "Tes cetak gagal");
  } finally {
    button.disabled = false;
    el("testFrame").disabled = !currentProof;
  }
};

function openRename(frame) {
  renameId = frame.id;
  el("renameInput").value = frame.name;
  el("renameError").textContent = "";
  renderTouchKeys("renameKeyboard", "renameInput", "renameError");
  el("renameFrameDialog").showModal();
  el("renameInput").select();
}

el("cancelRename").onclick = () => el("renameFrameDialog").close();
el("renameFrameForm").onsubmit = async (event) => {
  event.preventDefault();
  const name = el("renameInput").value.trim();
  if (!name) {
    el("renameError").textContent = "Masukkan nama bingkai.";
    return;
  }
  el("saveRename").disabled = true;
  try {
    const res = await fetch("/api/admin/frames/" + encodeURIComponent(renameId), {
      method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name }),
    });
    const data = await res.json();
    if (!data.ok) throw new Error(data.error);
    el("renameFrameDialog").close();
    renderExistingFrames(data.frames);
    showToast("Nama bingkai disimpan");
  } catch (error) {
    el("renameError").textContent = error.message || "Nama gagal disimpan.";
  } finally {
    el("saveRename").disabled = false;
  }
};

function renderExistingFrames(frames) {
  const list = el("existingFramesList");
  list.replaceChildren();
  if (activeFrameId) renderBuilderPreview(frames.find((f) => f.id === activeFrameId));
  for (const frame of frames) {
    const card = document.createElement("div");
    card.className = "admin-frame-card";
    card.innerHTML = `
      <img alt="">
      <strong></strong>
      <small></small>
      <button class="btn btn-secondary btn-sm preview-frame">Preview 4R</button>
      <button class="btn btn-ghost btn-sm rename-frame">Ubah Nama</button>
      <button class="btn btn-danger btn-sm delete-frame">Hapus</button>`;
    card.querySelector("img").src = "/frames/" + encodeURIComponent(frame.file) + "?t=" + Date.now();
    card.querySelector("strong").textContent = frame.name;
    card.querySelector("small").textContent = frame.slot_count + " slot · " + frame.width + " × " + frame.height;
    card.querySelector(".preview-frame").onclick = () => {
      renderBuilderPreview(frame);
      el("proofPanel").scrollIntoView({ block: "nearest" });
    };
    card.querySelector(".rename-frame").onclick = () => openRename(frame);
    card.querySelector(".delete-frame").onclick = async () => {
      const res = await fetch("/api/admin/frames/" + encodeURIComponent(frame.id), { method: "DELETE" });
      const data = await res.json();
      if (data.ok) {
        renderExistingFrames(data.frames);
        showToast("Bingkai dihapus");
      }
    };
    list.appendChild(card);
  }
}

/* 4. Settings & RFID */
function fillPrinters(names, selected) {
  const select = el("cfgPrinterName");
  select.replaceChildren(...names.map((name) => new Option(name, name)));
  if (selected && !names.includes(selected)) {
    select.add(new Option(selected + " (tidak terdeteksi)", selected));
  }
  select.value = selected || "SIMULATION";
}

function previewBrand() {
  const branch = el("cfgBranchName").value.trim() || "Cabang Utama";
  const tagline = el("cfgBranchTagline").value.trim();
  el("previewName").textContent = el("cfgAppName").value.trim() || "PhotoBox Studio";
  el("previewSubtitle").textContent = [branch, tagline].filter(Boolean).join(" · ");
}

let initialSettings;
async function loadAdminData() {
  initialSettings = null;
  const res = await fetch("/api/admin/settings");
  const data = await res.json();
  const s = data.settings;

  el("cfgAppName").value = s.app_name || "PhotoBox Studio";
  el("cfgBranchName").value = s.branch_name || "Cabang Utama";
  el("cfgBranchTagline").value = s.branch_tagline ?? "300 DPI Offline";
  previewBrand();
  el("cfgHeroEyebrow").value = s.hero_eyebrow || "";
  el("cfgHeroTitle").value = s.hero_title || "";
  el("cfgHeroHighlight").value = s.hero_highlight || "";
  el("cfgHeroDesc").value = s.hero_desc || "";
  el("cfgNewPin").value = "";
  el("cfgTriggerMode").value = s.trigger_mode;
  el("cfgRfidMode").value = s.rfid_validation_mode;
  el("cfgCameraMode").value = s.camera_mode;
  el("cfgMotion").value = s.motion_mode;
  el("cfgQrSeconds").value = s.qr_display_seconds;
  el("cfgResolution").value = s.webcam_resolution;
  el("cfgJpegQuality").value = String(s.webcam_jpeg_quality);
  el("cfgDriveHighRes").value = String(s.gdrive_high_res);
  const camSelect = el("cfgWebcamIndex");
  let webcams = data.webcams && data.webcams.length ? data.webcams : [{ index: 0, label: "Kamera #0" }];

  // Enrich with real browser/Windows Media Foundation camera labels (e.g. EOS Webcam Utility)
  if (navigator.mediaDevices?.enumerateDevices) {
    try {
      const devices = await navigator.mediaDevices.enumerateDevices();
      const videoInputs = devices.filter((d) => d.kind === "videoinput");
      if (videoInputs.length) {
        webcams = videoInputs.map((d, idx) => ({
          index: idx,
          label: d.label || `Kamera #${idx}`,
        }));
      }
    } catch (_) {}
  }

  const dslrs = (data.dslr_devices || []).map((d) => ({
    value: "DIGICAMCONTROL",
    label: `${d.name} (DSLR via digiCamControl)`,
  }));
  camSelect.innerHTML = [
    ...webcams.map((c) => `<option value="WEBCAM:${c.index}" data-label="${c.label}">${c.label}</option>`),
    ...dslrs.map((d) => `<option value="${d.value}">${d.label}</option>`),
  ].join("");

  if (s.camera_mode === "DIGICAMCONTROL" && dslrs.length) {
    camSelect.value = "DIGICAMCONTROL";
  } else {
    const savedLabel = (s.webcam_label || "").toLowerCase();
    const matchedOpt =
      Array.from(camSelect.options).find((o) => savedLabel && (o.dataset.label || "").toLowerCase() === savedLabel) ||
      Array.from(camSelect.options).find((o) => savedLabel && (o.dataset.label || "").toLowerCase().includes(savedLabel));
    camSelect.value = matchedOpt ? matchedOpt.value : `WEBCAM:${s.webcam_index ?? 0}`;
  }

  camSelect.onchange = () => {
    if (camSelect.value === "DIGICAMCONTROL") {
      el("cfgCameraMode").value = "DIGICAMCONTROL";
    } else if (camSelect.value.startsWith("WEBCAM:")) {
      el("cfgCameraMode").value = "WEBCAM";
    }
  };
  el("cfgDigicamUrl").value = s.digicam_url;
  el("cfgCountdown").value = s.countdown_seconds;
  el("cfgExtraShots").value = s.extra_shots;
  el("cfgAutoProceed").value = s.auto_proceed_seconds ?? 120;
  el("cfgPrintSim").value = String(Boolean(s.print_simulation));

  fillPrinters(data.printers || ["SIMULATION"], s.printer_name);

  el("lastOutputLabel").textContent = data.last_output ? `Output terakhir: ${data.last_output}` : "Belum ada output.";
  el("cfgGdriveEnabled").value = String(s.gdrive_enabled !== false);
  el("cfgGdriveFolder").value = s.gdrive_root_folder || "Ombra_PhotoBox_Sessions";
  el("cfgVoucherRequired").value = String(s.voucher_required !== false);
  el("cfgUniversalCode").value = s.universal_voucher_code || "ombra#123";
  const gd = data.gdrive_status || {};
  el("gdriveStatusBadge").innerHTML = `<span class="${gd.connected ? "badge-ok" : "badge-warn"}">${gd.message || "Belum terhubung"}</span>`;
  initialSettings = readSettings();
  renderExistingFrames(data.frames || []);
  renderSlotRows();
}

function readSettings() {
  return {
    app_name: el("cfgAppName").value.trim() || "PhotoBox Studio",
    branch_name: el("cfgBranchName").value.trim() || "Cabang Utama",
    branch_tagline: el("cfgBranchTagline").value.trim(),
    hero_eyebrow: el("cfgHeroEyebrow").value.trim(),
    hero_title: el("cfgHeroTitle").value.trim(),
    hero_highlight: el("cfgHeroHighlight").value.trim(),
    hero_desc: el("cfgHeroDesc").value.trim(),
    trigger_mode: el("cfgTriggerMode").value,
    rfid_validation_mode: el("cfgRfidMode").value,
    camera_mode: el("cfgCameraMode").value,
    motion_mode: el("cfgMotion").value,
    qr_display_seconds: Number(el("cfgQrSeconds").value),
    webcam_resolution: el("cfgResolution").value,
    webcam_jpeg_quality: Number(el("cfgJpegQuality").value),
    gdrive_high_res: el("cfgDriveHighRes").value === "true",
    webcam_index: el("cfgWebcamIndex").value.startsWith("WEBCAM:") ? Number(el("cfgWebcamIndex").value.split(":")[1]) : 0,
    webcam_label: el("cfgWebcamIndex").selectedOptions[0]?.dataset?.label || "",
    digicam_url: el("cfgDigicamUrl").value.trim(),
    countdown_seconds: Number(el("cfgCountdown").value),
    extra_shots: Number(el("cfgExtraShots").value),
    auto_proceed_seconds: Number(el("cfgAutoProceed").value || 120),
    printer_name: el("cfgPrinterName").value,
    print_simulation: el("cfgPrintSim").value === "true",
    gdrive_enabled: el("cfgGdriveEnabled").value === "true",
    gdrive_root_folder: el("cfgGdriveFolder").value.trim() || "Ombra_PhotoBox_Sessions",
    voucher_required: el("cfgVoucherRequired").value === "true",
    universal_voucher_code: el("cfgUniversalCode").value.trim() || "ombra#123",
  };
}

async function saveSettings() {
  if (!initialSettings) return showToast("Pengaturan belum dimuat");
  if (!el("cfgQrSeconds").checkValidity()) return showToast("Durasi QR harus 5–300 detik.");
  const current = readSettings();
  const payload = Object.fromEntries(
    Object.entries(current).filter(([key, value]) => value !== initialSettings[key])
  );
  const newPin = el("cfgNewPin").value.trim();
  if (newPin) payload.admin_pin = newPin;
  try {
    const res = await fetch("/api/admin/settings", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!res.ok || !(await res.json()).ok) return showToast("Gagal menyimpan");
    initialSettings = current;
    el("cfgNewPin").value = "";
    showToast("Pengaturan disimpan");
  } catch (_) {
    showToast("Gagal menyimpan. Periksa koneksi ke server.");
  }
}

async function loadRfidCards() {
  const res = await fetch("/api/admin/rfid");
  const data = await res.json();
  const list = el("rfidList");
  list.innerHTML = (data.cards || [])
    .map(
      (c) => `
      <div style="display:flex;justify-content:space-between;align-items:center;padding:7px 0;border-bottom:1px solid var(--border);font-size:13px;">
        <div><strong>${c.uid}</strong> — ${c.label}</div>
        <button class="btn btn-danger btn-sm" data-uid="${c.uid}">Hapus</button>
      </div>`
    )
    .join("");

  list.querySelectorAll("[data-uid]").forEach((btn) => {
    btn.onclick = async () => {
      await fetch("/api/admin/rfid", {
        method: "DELETE",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ uid: btn.dataset.uid }),
      });
      loadRfidCards();
      showToast(`Kartu ${btn.dataset.uid} dihapus`);
    };
  });
}

/* Bindings */
renderPinKeyboard();
el("btnLogin").onclick = login;
el("pinInput").addEventListener("input", () => { el("pinError").textContent = ""; });
el("pinInput").addEventListener("keydown", (e) => { if (e.key === "Enter") login(); });
el("btnScanDevices").onclick = loadDevices;
el("btnRefreshHistory").onclick = loadHistory;
for (const id of ["cfgAppName", "cfgBranchName", "cfgBranchTagline"]) {
  el(id).addEventListener("input", previewBrand);
}
el("btnSaveBrand").onclick = saveSettings;
el("btnSaveSettings").onclick = saveSettings;
el("btnSavePrinter").onclick = saveSettings;
for (const [id, change] of [["qrLess", -5], ["qrMore", 5]]) {
  el(id).onclick = () => {
    const field = el("cfgQrSeconds");
    field.value = Math.max(5, Math.min(300, Math.round(Number(field.value) || 20) + change));
  };
}
el("btnSaveGdrive").onclick = saveSettings;
el("btnConnectGdrive").onclick = async () => {
  showToast("Membuka login Google di browser...");
  const res = await fetch("/api/admin/gdrive/connect", { method: "POST" });
  const data = await res.json();
  showToast(data.message || data.error || "Selesai");
  loadAdminData();
};

el("frameFileInput").onchange = async (event) => {
  const input = event.target;
  const file = input.files[0];
  renderBuilderPreview(null, true);
  if (!file) return;
  el("btnUploadFrame").disabled = true;
  const fd = new FormData();
  fd.append("file", file);
  try {
    const res = await fetch("/api/admin/frames/detect-slots", { method: "POST", body: fd });
    const data = await res.json();
    if (file !== input.files[0]) return;
    if (!data.ok) throw new Error();
    builderImgSize = { w: data.width, h: data.height };
    if (data.slots.length) {
      builderSlots = data.slots;
      el("framePresetSelect").value = "custom";
      renderSlotRows();
      renderBuilderPreview();
      showToast("Terdeteksi " + data.slots.length + " kotak foto");
    } else {
      if (el("framePresetSelect").value === "custom") el("framePresetSelect").value = "1x3";
      applyFramePreset(el("framePresetSelect").value, data.width, data.height);
    }
  } catch (_) {
    if (file !== input.files[0]) return;
    const image = new Image();
    image.src = URL.createObjectURL(file);
    try {
      await image.decode();
      if (file !== input.files[0]) return;
      builderImgSize = { w: image.naturalWidth, h: image.naturalHeight };
      applyFramePreset(el("framePresetSelect").value, builderImgSize.w, builderImgSize.h);
    } catch (_) {
      showToast("File bingkai tidak dapat dibaca.");
    } finally {
      URL.revokeObjectURL(image.src);
    }
  } finally {
    if (file === input.files[0]) el("btnUploadFrame").disabled = false;
  }
};

el("framePresetSelect").onchange = () => {
  applyFramePreset(el("framePresetSelect").value, builderImgSize.w, builderImgSize.h);
};

el("btnAddSlotRow").onclick = () => {
  builderSlots.push({ x: 50, y: 50, w: 300, h: 300 });
  renderSlotRows();
  renderBuilderPreview();
};

el("btnUploadFrame").onclick = async () => {
  const file = el("frameFileInput").files[0];
  if (!file) return showToast("Pilih file bingkai terlebih dahulu");
  if (!currentProof || activeFrameId) {
    if (activeFrameId) renderBuilderPreview();
    return showToast("Periksa pratinjau draf sebelum menyimpan.");
  }
  const fd = draftForm(file);
  const res = await fetch("/api/admin/frames", { method: "POST", body: fd });
  const data = await res.json();
  if (data.ok) {
    el("frameFileInput").value = "";
    el("frameNameInput").value = "";
    activeFrameId = data.frame.id;
    renderExistingFrames(data.frames);
    showToast("Bingkai baru disimpan");
  } else {
    showToast(data.error || "Gagal menyimpan bingkai");
  }
};

el("btnTestDslr").onclick = () => testCamera(true);
el("btnTestCapture").onclick = () => testCamera(el("cfgCameraMode").value === "DIGICAMCONTROL");
async function testCamera(dslr) {
  const info = el("testCaptureInfo");
  const img = el("testCaptureImg");
  const button = el("btnTestCapture");
  el("btnTestDslr").disabled = button.disabled = true;
  img.classList.add("hidden");
  info.textContent = "Menguji kamera…";
  let stream;
  try {
    let res;
    let source = "Foto uji";
    if (!dslr && el("cfgCameraMode").value === "WEBCAM" && navigator.mediaDevices?.getUserMedia) {
      const settings = readSettings();
      stream = await openWebcam(settings.webcam_label, settings.webcam_index, settings.webcam_resolution);
      const video = document.createElement("video");
      video.srcObject = stream;
      video.muted = true;
      await video.play();
      await new Promise((resolve) => setTimeout(resolve, 450));
      source = stream.getVideoTracks()[0].label || "Webcam";
      const fd = new FormData();
      fd.append("file", await webcamJpeg(video, settings.webcam_jpeg_quality), "admin_test.jpg");
      fd.append("session_id", "ADMIN-TEST");
      fd.append("shot_index", "1");
      res = await fetch("/api/camera/upload", { method: "POST", body: fd });
    } else {
      res = await fetch("/api/camera/capture", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_id: "ADMIN-TEST", shot_index: 1, dslr_test: dslr }),
      });
    }
    const data = await res.json();
    if (!res.ok || !data.ok) throw new Error(data.error || "Test capture gagal");
    if (data.camera) source = data.camera + " · " + (data.bytes / 1048576).toFixed(1) + " MB";
    img.src = data.url;
    await img.decode();
    img.classList.remove("hidden");
    info.textContent = source + " · Foto aktual " + img.naturalWidth + " × " + img.naturalHeight + " px";
  } catch (err) {
    info.textContent = "Gagal menguji kamera. " + err.message;
  } finally {
    stream?.getTracks().forEach((t) => t.stop());
    el("btnTestDslr").disabled = button.disabled = false;
  }
};

el("btnAddRfid").onclick = async () => {
  const uid = el("newRfidUid").value.trim();
  const label = el("newRfidLabel").value.trim();
  if (!uid) return showToast("UID wajib diisi");
  const res = await fetch("/api/admin/rfid", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ uid, label }),
  });
  const data = await res.json();
  if (!res.ok) return showToast(data.error || "Gagal menambah kartu");
  el("newRfidUid").value = "";
  el("newRfidLabel").value = "";
  loadRfidCards();
  showToast("Kartu RFID didaftarkan");
};

el("btnReprintLast").onclick = async () => {
  const res = await fetch("/api/admin/reprint", { method: "POST" });
  const data = await res.json();
  showToast(data.ok ? `Reprint: ${data.file}` : data.error || "Gagal reprint");
};

let cachedVouchers = [];
async function loadVouchers() {
  const res = await fetch("/api/admin/vouchers");
  const data = await res.json();
  cachedVouchers = data.vouchers || [];
  const st = data.stats || { total: 0, available: 0, used: 0 };
  el("voucherStatsText").textContent = `Total: ${st.total} · Tersedia: ${st.available} · Terpakai: ${st.used}`;
  renderVouchersTable();
}

function renderVouchersTable() {
  const filter = el("voucherFilterSelect").value;
  const rows = cachedVouchers.filter((v) => {
    if (filter === "available") return !v.used;
    if (filter === "used") return Boolean(v.used);
    return true;
  });
  const body = el("vouchersBody");
  body.innerHTML = rows.length
    ? rows
        .map(
          (v) => `
      <tr>
        <td><strong style="letter-spacing:0.06em;">${v.code}</strong></td>
        <td><span class="${v.used ? "badge-warn" : "badge-ok"}">${v.used ? "Terpakai" : "Tersedia"}</span></td>
        <td style="font-size:12px;color:var(--ink-muted);">${v.used_at ? `${new Date(v.used_at).toLocaleString("id-ID")} (${v.session_id || "-"})` : "-"}</td>
        <td><button class="btn btn-danger btn-sm" data-del-voucher="${v.code}">Hapus</button></td>
      </tr>`
        )
        .join("")
    : `<tr><td colspan="4" style="color:var(--ink-muted);">Tidak ada voucher pada filter ini.</td></tr>`;

  body.querySelectorAll("[data-del-voucher]").forEach((btn) => {
    btn.onclick = async () => {
      await fetch(`/api/admin/vouchers/${encodeURIComponent(btn.dataset.delVoucher)}`, { method: "DELETE" });
      showToast(`Voucher ${btn.dataset.delVoucher} dihapus`);
      loadVouchers();
    };
  });
}

el("voucherFilterSelect").onchange = renderVouchersTable;
el("btnSaveVoucherSettings").onclick = saveSettings;
el("btnGen100Vouchers").onclick = async () => {
  const res = await fetch("/api/admin/vouchers/generate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ count: 100 }),
  });
  const data = await res.json();
  if (data.ok) {
    showToast(`Berhasil menambah ${data.added_count} voucher baru`);
    loadVouchers();
  }
};
el("btnExportVouchers").onclick = async () => {
  const button = el("btnExportVouchers");
  button.disabled = true;
  try {
    const res = await fetch("/api/admin/vouchers/export", { method: "POST", cache: "no-store" });
    if (res.headers.get("content-type")?.includes("application/json")) {
      const data = await res.json();
      if (!data.ok) return showToast(data.error);
      if (!data.cancelled) showToast(data.count + " voucher tersimpan di " + data.filename);
      return;
    }
    if (!res.ok) throw new Error();
    const url = URL.createObjectURL(await res.blob());
    const link = document.createElement("a");
    link.href = url;
    link.download = "vouchers_tersedia.txt";
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
  } catch (_) {
    showToast("Gagal mengunduh voucher. Coba lagi.");
  } finally {
    button.disabled = false;
  }
};
el("btnCopyAvailableVouchers").onclick = async () => {
  const avail = cachedVouchers.filter((v) => !v.used).map((v) => v.code);
  if (!avail.length) return showToast("Tidak ada voucher tersedia");
  try {
    await navigator.clipboard.writeText(avail.join("\n"));
    showToast(`${avail.length} kode voucher tersalin ke clipboard`);
  } catch (_) {
    showToast("Gunakan tombol Download .txt");
  }
};

el("btnStartDigicam").onclick = async () => {
  const res = await fetch("/api/admin/camera/start-digicam", { method: "POST" });
  const data = await res.json();
  showToast(data.message || (data.ok ? "digiCamControl dijalankan" : "Gagal"));
};
