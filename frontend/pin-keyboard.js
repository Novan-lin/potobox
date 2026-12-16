function renderPinKeyboard() {
  renderTouchKeys("pinKeyboard", "pinInput", "pinError");
}

function renderTouchKeys(keyboardId, inputId, errorId, uppercase = true) {
  const keyboard = document.getElementById(keyboardId);
  const input = document.getElementById(inputId);
  const rows = [
    [..."1234567890"],
    [..."QWERTYUIOP"],
    [..."ASDFGHJKL#"],
    [uppercase ? "abc" : "ABC", ..."ZXCVBNM", "-", "@"],
    ["Hapus semua", "Spasi", "⌫"],
  ];

  keyboard.replaceChildren();
  for (const keys of rows) {
    const row = document.createElement("div");
    row.className = "kb-row";
    for (const key of keys) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "kb-key";
      const value = uppercase || key.length > 1 ? key : key.toLowerCase();
      button.textContent = value;
      if (key.length > 1 || key === "⌫") button.classList.add("wide");
      if (key === "⌫") button.setAttribute("aria-label", "Hapus satu karakter");
      button.onclick = () => {
        document.getElementById(errorId).textContent = "";
        const start = input.selectionStart;
        const end = input.selectionEnd;
        if (key === "abc" || key === "ABC") {
          renderTouchKeys(keyboardId, inputId, errorId, !uppercase);
        } else if (key === "Hapus semua") {
          input.value = "";
        } else if (key === "⌫") {
          input.setRangeText("", start === end ? Math.max(0, start - 1) : start, end, "end");
        } else if (input.value.length - (end - start) < input.maxLength) {
          input.setRangeText(key === "Spasi" ? " " : value, start, end, "end");
        }
        input.focus({ preventScroll: true });
      };
      row.appendChild(button);
    }
    keyboard.appendChild(row);
  }
}
