/* Shared by the kiosk and Studio Admin. Keep the selected device on every retry. */
const webcamSizes = {
  "720p": [1280, 720],
  "1080p": [1920, 1080],
  "2160p": [3840, 2160],
};

async function openWebcam(label, index, resolution) {
  const media = navigator.mediaDevices;
  const cameras = async () => (await media.enumerateDevices()).filter((d) => d.kind === "videoinput");
  let devices = await cameras();
  if (!devices.some((d) => d.label)) {
    // Device names may be hidden until permission is granted.
    const permissionStream = await media.getUserMedia({ video: true, audio: false });
    try {
      devices = await cameras();
    } finally {
      permissionStream.getTracks().forEach((t) => t.stop());
    }
  }
  const name = label.toLowerCase();
  const selected = (name && devices.find((d) => d.label.toLowerCase() === name)) ||
    (name && devices.find((d) => d.label.toLowerCase().includes(name))) ||
    devices[index] || devices[0];
  const device = selected?.deviceId ? { deviceId: { exact: selected.deviceId } } : {};
  const auto = resolution === "auto";
  const preferred = auto ? webcamSizes["2160p"] : webcamSizes[resolution] || webcamSizes["720p"];
  // Ideal dimensions allow e.g. a 576p virtual camera to negotiate its own size.
  // Some drivers instead fail to start, so retry progressively lower requests.
  const sizes = Object.values(webcamSizes).reverse().filter(([width]) => width <= preferred[0]);
  for (const [width, height] of sizes) {
    try {
      const video = { ...device, width: { ideal: width }, height: { ideal: height } };
      if (auto) video.resizeMode = { ideal: "none" };
      return await media.getUserMedia({ video, audio: false });
    } catch (error) {
      if (!["OverconstrainedError", "NotReadableError", "AbortError"].includes(error.name)) throw error;
    }
  }
  return media.getUserMedia({ video: device, audio: false });
}

async function webcamJpeg(video, quality) {
  const canvas = document.createElement("canvas");
  canvas.width = video.videoWidth;
  canvas.height = video.videoHeight;
  if (!canvas.width || !canvas.height) throw new Error("Video belum siap");
  canvas.getContext("2d").drawImage(video, 0, 0);
  const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", Number(quality) === 100 ? 1 : 0.95));
  if (!blob) throw new Error("Foto tidak berhasil disimpan");
  return blob;
}
