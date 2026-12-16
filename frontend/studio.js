/* Revenue is estimated from physical jobs only. Balances always show current stock. */
const studioKeys = ["price", "extra", "paper", "ink", "warning"];
const rupiah = n => "Rp" + n.toLocaleString("id-ID");
let studioRevision;
let reportRequest = 0;

function showBalances(settings) {
  studioRevision = settings.revision;
  for (const key of studioKeys) el(key).value = settings[key] ?? "";
  let warn = false;
  for (const key of ["paper", "ink"]) {
    const value = settings[key];
    const low = value !== null && value <= settings.warning;
    warn ||= low;
    el(key + "Card").classList.toggle("low-stock", low);
    el(key + "Left").textContent = value === null ? "—" : value.toLocaleString("id-ID");
    el(key + "Label").textContent = value === null ? "Belum diatur" :
      value === 0 ? "Habis · isi ulang" : low ? "Lembar tersisa · stok rendah" : "Lembar tersisa";
  }
  el("stockAlert").classList.toggle("hidden", !warn);
}

function showReport(data) {
  const date = new Date(data.date + "T12:00:00");
  const month = date.toLocaleDateString("id-ID", { month: "long", year: "numeric" });
  el("studioDate").value = data.date;
  el("dayLabel").textContent = date.toLocaleDateString("id-ID", { dateStyle: "long" });
  el("monthLabel").textContent = month;
  el("studioPeriod").textContent = month + " · Semua cetakan fisik";
  for (const prefix of ["day", "month"]) {
    const rows = data.days.filter(row => prefix === "month" || row.day === data.date);
    const sum = key => rows.reduce((total, row) => total + row[key], 0);
    el(prefix + "Total").textContent = rupiah(sum("revenue"));
    el(prefix + "Count").textContent = sum("sessions") + " sesi · " + sum("sheets") + " lembar";
  }
  const body = el("studioRows");
  body.replaceChildren();
  for (const row of data.days) {
    const tr = body.insertRow();
    tr.classList.toggle("selected-day", row.day === data.date);
    for (const value of [row.day.slice(-2), row.sessions, row.sheets, rupiah(row.revenue)]) {
      tr.insertCell().textContent = value;
    }
  }
  if (!data.days.length) {
    const cell = body.insertRow().insertCell();
    cell.colSpan = 4;
    cell.textContent = "Belum ada cetakan fisik bulan ini.";
  }
}

async function loadStudio(refreshBalances = true) {
  const current = ++reportRequest;
  el("saveStudio").disabled = true;
  try {
    const response = await fetch("/api/admin/studio?date=" + el("studioDate").value);
    const data = await response.json();
    if (current !== reportRequest) return;
    if (!data.ok) throw new Error(data.error);
    showReport(data);
    if (refreshBalances || studioRevision === undefined) showBalances(data.settings);
    el("saveStudio").disabled = false;
  } catch (err) {
    showToast(err.message);
  }
}

el("studioToday").onclick = () => { el("studioDate").value = ""; loadStudio(false); };
el("studioDate").onchange = () => loadStudio(false);
el("studioRefresh").onclick = () => loadStudio();
el("studioForm").onsubmit = async event => {
  event.preventDefault();
  const body = { revision: studioRevision };
  for (const key of studioKeys) body[key] = el(key).value === "" ? null : Number(el(key).value);
  el("saveStudio").disabled = true;
  try {
    const response = await fetch("/api/admin/studio", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
    const data = await response.json();
    if (!data.ok) throw new Error(data.error);
    showBalances(data.settings);
    showToast("Tarif dan stok tersimpan.");
  } catch (err) {
    showToast(err.message);
  } finally {
    el("saveStudio").disabled = false;
  }
};

let padField;
let digits;
let replaceDigits;
function drawPad() {
  el("padNumber").textContent = digits ? Number(digits).toLocaleString("id-ID") : "—";
}
for (const key of studioKeys) {
  const input = el(key);
  input.type = "number";
  input.min = 0;
  input.max = ["price", "extra"].includes(key) ? 100000000 : 1000000;
  input.inputMode = "none";
  input.onclick = () => {
    padField = input;
    digits = input.value;
    replaceDigits = true;
    el("padTitle").textContent = input.labels[0].textContent;
    drawPad();
    el("studioPad").showModal();
  };
}
for (const key of [..."123456789", "Hapus", "0", "⌫"]) {
  const button = document.createElement("button");
  button.className = "btn btn-secondary";
  button.textContent = key;
  button.onclick = () => {
    if (key === "Hapus") digits = "";
    else if (key === "⌫") digits = digits.slice(0, -1);
    else {
      const next = Number((replaceDigits ? "" : digits) + key);
      if (next <= Number(padField.max)) digits = String(next);
    }
    replaceDigits = false;
    drawPad();
  };
  el("padKeys").append(button);
}
el("padCancel").onclick = () => el("studioPad").close();
el("padApply").onclick = () => {
  padField.value = digits || (padField.required ? "0" : "");
  el("studioPad").close();
};
