import { FaceKit, rockyDefault } from "./rocky-face.js";

const moods = Object.keys(rockyDefault.emotions);
const base = FaceKit.resolve(rockyDefault, moods);
FaceKit.setFallback(base);

// The activity strip is 128 pixels wide, with one 64-pixel frame per row.
export function activityPixels(canvas, clip, now) {
  if (!clip?.png) {
    canvas.rockyClip = null;
    return null;
  }
  if (canvas.rockyClip?.png !== clip.png) {
    const image = new Image();
    image.src = "data:image/png;base64," + clip.png;
    canvas.rockyClip = {png: clip.png, image, start: now, frame: -1};
  }
  const cache = canvas.rockyClip, img = cache.image;
  if (!img.complete || img.naturalWidth !== 128 || !img.naturalHeight || img.naturalHeight % 64) return null;
  const frame = Math.floor((now - cache.start) * clip.fps / 1000) % (img.naturalHeight / 64);
  if (frame !== cache.frame) {
    const context = canvas.getContext("2d");
    context.drawImage(img, 0, frame * 64, 128, 64, 0, 0, 128, 64);
    const rgba = context.getImageData(0, 0, 128, 64).data;
    cache.pixels = new Uint8Array(8192);
    for (let i = 0; i < 8192; i++) cache.pixels[i] = rgba[i * 4];
    cache.frame = frame;
  }
  return cache.pixels;
}

export function rockyActivity(states) {
  const raw = states["sensor.rocky_activity"]?.state?.trim();
  if (!raw || /^(unknown|unavailable|none|null|-)$/i.test(raw)) return "";
  return raw.replace(/[_\s-]+/g, " ").toLowerCase()
    .replace(/^./, char => char.toUpperCase()).replace(/\bpictionary\b/g, "Pictionary");
}

class RockyCard extends HTMLElement {
  constructor() {
    super();
    const root = this.attachShadow({mode: "open"});
    root.innerHTML = `
      <style>
        :host{display:block;min-height:0}
        ha-card{display:flex;flex-direction:column;background:#0a0d14;color:#f1f5fb;border-radius:16px;overflow:hidden;height:100%}
        header,nav{display:flex;align-items:center;gap:6px}
        header{padding:12px 16px;font-weight:600}
        small{margin-right:auto;color:#f2b45c;font-weight:400}
        button{cursor:pointer;background:transparent;color:#b6c4d6;border:0;border-radius:8px;font:inherit;font-size:13px;padding:6px 10px}
        button[aria-pressed=true]{background:#293442;color:white}
        button:is(:hover,:focus-visible){color:#f2b45c}
        header{flex-wrap:wrap}
        nav{gap:2px;flex-wrap:wrap}
        :host([compact]) button{padding:5px 7px}
        main{flex:1;min-height:0;display:grid;place-items:center;position:relative;aspect-ratio:2}
        canvas,img{position:absolute;width:100%;height:100%;object-fit:contain}
        canvas{image-rendering:pixelated}
        footer{font-size:14px;line-height:1.5;padding:12px 16px;overflow-wrap:anywhere;max-height:7em;overflow:auto}
        footer:empty,[hidden]{display:none}
        :host([compact]){height:100%}
        :host([compact]) header{padding:3px 8px}
        :host([compact]) main{aspect-ratio:auto}
        :host([compact]) footer{display:none}
        :host([embedded]) header{display:none}
      </style>
      <ha-card>
        <header>Rocky <small></small><nav>
          <button>Face</button><button>Live</button><button>Snapshot</button><button hidden>Back</button>
        </nav></header>
        <main><canvas width="128" height="64" aria-label="Rocky's face"></canvas>
          <span hidden>Camera unavailable</span><img hidden alt="Rocky's camera" referrerpolicy="no-referrer"></main>
        <footer></footer>
      </ha-card>`;
    this.canvas = root.querySelector("canvas");
    this.image = root.querySelector("img");
    this.message = root.querySelector("span");
    this.caption = root.querySelector("footer");
    this.buttons = root.querySelectorAll("button");
    this.buttons[0].onclick = () => this.view(false);
    this.buttons[1].onclick = () => this.view(true);
    this.buttons[2].onclick = () => this.view(true, true);
    this.buttons[3].onclick = () => this.dispatchEvent(new Event("back"));
    this.image.onerror = () => {
      if (!this.isConnected || !this.live || !this.image.hasAttribute("src")) return;
      this.image.hidden = true;
      this.message.hidden = false;
      this.message.textContent = this.still ? "Snapshot unavailable · Try Refresh" : "Camera unavailable · Retrying…";
      clearTimeout(this.retry);
      if (this.still) return;
      this.retry = setTimeout(() => { this.stopStream(); this.refresh(); }, 5000);
    };
    this.sim = new FaceKit.Sim(base);
    this.refresh = this.refresh.bind(this);
    this.draw = this.draw.bind(this);
  }

  setConfig(config) {
    this.camera = config.camera || "camera.rocky";
    this.toggleAttribute("compact", !!config.compact);
    this.buttons[3].hidden = !config.compact;
    this.view(config.view === "camera" || config.view === "snapshot", config.view === "snapshot");
  }

  view(camera, still = false) {
    this.stopStream();
    this.live = camera;
    this.still = still;
    this.buttons[0].setAttribute("aria-pressed", String(!camera));
    this.buttons[1].setAttribute("aria-pressed", String(camera && !still));
    this.buttons[2].setAttribute("aria-pressed", String(still));
    this.buttons[2].textContent = still ? "Refresh" : "Snapshot";
    this.image.alt = still ? "Rocky camera snapshot" : "Rocky live camera";
    this.refresh();
  }

  connectedCallback() {
    document.addEventListener("visibilitychange", this.refresh);
    this.refresh();
  }
  disconnectedCallback() {
    document.removeEventListener("visibilitychange", this.refresh);
    this.refresh();
  }

  set hass(hass) {
    this.context = hass;
    const entity = key => hass.states["sensor.rocky_" + key];
    const on = key => hass.states["binary_sensor.rocky_" + key]?.state === "on";
    const pack = entity("face_pack")?.attributes.pack;
    if (pack !== this.pack) {
      this.pack = pack;
      this.sim.setPack(pack?.emotions ? FaceKit.resolve(pack, moods) : base);
    }
    const emotion = on("thinking") ? "thinking" : entity("emotion")?.state;
    const mood = moods.includes(emotion) ? emotion : "neutral";
    if (this.sim.emotion !== mood) this.sim.setEmotion(mood);
    this.sim.setAsleep(!on("awake"));
    this.animation = on("robot") && on("awake") && entity("activity")?.attributes.animation;
    const speech = hass.states["binary_sensor.rocky_speech"]?.attributes.speech;
    this.sim.talking = on("speech") || on("speaking");
    this.sim.mouthLevel = speech?.level || 0;
    this.shadowRoot.querySelector("small").textContent = !on("robot") ? "Offline" :
      !on("awake") ? "Sleeping" : rockyActivity(hass.states) ||
      (this.sim.talking ? "Speaking" : on("focus") ? "Focus" : on("hearing") ? "Hearing you" : mood);
    const text = key => entity(key)?.attributes[key] || "";
    const said = speech?.lines?.filter(line => line[1] <= speech.pos).map(line => line[0]).join(" ") ?? text("last_said");
    const transcript = [text("last_heard"), said].filter(Boolean).join("  /  ");
    if (this.caption.textContent !== transcript) {
      this.caption.textContent = transcript;
      this.caption.scrollTop = this.caption.scrollHeight;
    }
    this.refresh();
  }

  stopStream() {
    clearTimeout(this.retry);
    this.image.removeAttribute("src");
    this.image.hidden = true;
  }
  refresh() {
    const visible = this.isConnected && !document.hidden;
    this.canvas.hidden = !!this.live;
    if (visible && !this.live) {
      this.frame ??= requestAnimationFrame(this.draw);
    } else {
      cancelAnimationFrame(this.frame);
      this.frame = null;
    }
    if (this.still && this.image.hasAttribute("src") && this.isConnected) return;
    const camera = this.context?.states[this.camera];
    const token = camera?.attributes.access_token;
    if (!visible || !this.live || !token || camera.state === "unavailable") {
      this.stopStream();
      this.message.hidden = !this.live;
      this.message.textContent = camera ? "Camera unavailable" : "Waiting for " + this.camera;
      return;
    }
    const path = this.still ? "/api/camera_proxy/" : "/api/camera_proxy_stream/";
    const url = path + encodeURIComponent(this.camera) + "?token=" + encodeURIComponent(token) +
      (this.still ? "&time=" + Date.now() : "");
    if (this.image.getAttribute("src") !== url) {
      this.image.hidden = false;
      this.image.src = url;
    }
    this.message.hidden = !this.image.hidden;
  }
  draw(now) {
    this.frame = requestAnimationFrame(this.draw);
    if (now - (this.last || 0) < 33) return;
    this.last = now;
    this.sim.step(now);
    const art = !this.sim.talking && this.animation;
    FaceKit.paint(this.canvas, activityPixels(this.canvas, art, now) || this.sim.render(now));
  }
}
if (!customElements.get("rocky-card")) customElements.define("rocky-card", RockyCard);
