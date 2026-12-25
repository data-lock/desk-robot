import { FaceKit, rockyDefault } from "./rocky-face.js";

const moods = Object.keys(rockyDefault.emotions);
const base = FaceKit.resolve(rockyDefault, moods);
FaceKit.setFallback(base);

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
        main{flex:1;min-height:0;display:grid;place-items:center;position:relative;aspect-ratio:2}
        canvas,img{position:absolute;width:100%;height:100%;object-fit:contain}
        canvas{image-rendering:pixelated}
        footer{font-size:14px;line-height:1.5;padding:12px 16px;overflow-wrap:anywhere;max-height:7em;overflow:auto}
        footer:empty,[hidden]{display:none}
        :host([compact]){height:100%}
        :host([compact]) header{padding:3px 8px}
        :host([compact]) main{aspect-ratio:auto}
        :host([compact]) footer{display:none}
      </style>
      <ha-card>
        <header>Rocky <small></small><nav>
          <button>Face</button><button>Camera</button><button hidden>Back</button>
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
    this.buttons[2].onclick = () => this.dispatchEvent(new Event("back"));
    this.image.onerror = () => {
      this.image.hidden = true;
      this.message.hidden = false;
      clearTimeout(this.retry);
      this.retry = setTimeout(() => { this.stopStream(); this.refresh(); }, 5000);
    };
    this.sim = new FaceKit.Sim(base);
    this.refresh = this.refresh.bind(this);
    this.draw = this.draw.bind(this);
  }

  setConfig(config) {
    this.camera = config.camera || "camera.rocky";
    this.toggleAttribute("compact", !!config.compact);
    this.buttons[2].hidden = !config.compact;
    this.view(config.view === "camera");
  }

  view(camera) {
    this.live = camera;
    this.buttons[0].setAttribute("aria-pressed", String(!camera));
    this.buttons[1].setAttribute("aria-pressed", String(camera));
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
    const speech = hass.states["binary_sensor.rocky_speech"]?.attributes.speech;
    this.sim.talking = on("speech") || on("speaking");
    this.sim.mouthLevel = speech?.level || 0;
    this.shadowRoot.querySelector("small").textContent = !on("robot") ? "Offline" :
      this.sim.talking ? "Speaking" : on("focus") ? "Focus" : on("hearing") ? "Hearing you" :
      !on("awake") ? "Sleeping" : mood;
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
    this.message.hidden = true;
    if (visible && !this.live) {
      this.frame ??= requestAnimationFrame(this.draw);
    } else {
      cancelAnimationFrame(this.frame);
      this.frame = null;
    }
    const camera = this.context?.states[this.camera];
    const token = camera?.attributes.access_token;
    if (!visible || !this.live || !token || camera.state === "unavailable") {
      this.stopStream();
      this.message.hidden = !this.live;
      return;
    }
    const url = "/api/camera_proxy_stream/" + encodeURIComponent(this.camera) + "?token=" + encodeURIComponent(token);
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
    FaceKit.paint(this.canvas, this.sim.render(now));
  }
}
if (!customElements.get("rocky-card")) customElements.define("rocky-card", RockyCard);
