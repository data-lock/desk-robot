"""Install the card into the existing desktop-monitor dashboard with a reversible backup."""
from pathlib import Path
import subprocess
import sys

here = Path(__file__).resolve().parent
www = Path(sys.argv[1])
monitor = www / "desktop-monitor.js"
old = monitor.read_bytes()
source = old.decode("utf-8")
if "updateRockyFace(panel, mode, find)" in source:
    if "activityPixels(face.canvas" not in source:
        replacements = {
            'import { rockyActivity } from "./rocky-card.js?v=5";':
                'import { rockyActivity, activityPixels } from "./rocky-card.js?v=6";',
            'face.sim.talking = mode === "Speaking";':
                '''face.sim.talking = mode === "Speaking";
    face.animation = !face.sim.talking && find("sensor", "activity")?.attributes?.animation;''',
            "FaceKit.paint(face.canvas, sim.render(now));":
                "FaceKit.paint(face.canvas, activityPixels(face.canvas, face.animation, now) || sim.render(now));",
        }
        for before, after in replacements.items():
            if source.count(before) != 1:
                raise SystemExit("Unexpected Rocky desktop renderer. No changes written.")
            source = source.replace(before, after)
        subprocess.run(["node", "--input-type=module", "--check"], input=source.encode(), check=True)
elif 'import "./rocky-card.js"' not in source:
    anchor = '    const panel = this.element("rocky");'
    title = """'<h2>Rocky <small>'"""
    if source.count(anchor) != 1 or source.count(title) != 1:
        raise SystemExit("Unexpected desktop-monitor version. No changes written.")
    source = 'import "./rocky-card.js";\n' + source
    source = source.replace(anchor, anchor + """
    if (this.rockyViewer) {
      this.rockyViewer.hass = this.context;
      return;
    }""")
    source = source.replace(title, """'<h2>Rocky <button data-rocky-view style="font-size:12px">Camera</button><small>'""")
    handler = '  handleClick(event) {'
    if source.count(handler) != 1:
        raise SystemExit("Missing click handler")
    source = source.replace(handler, handler + """
    if (event.target.closest("[data-rocky-view]")) {
      this.stopRockyFace();
      clearInterval(this.rockyRotation);
      this.rockyRotation = null;
      this.rockyHtml = null;
      const viewer = this.rockyViewer = document.createElement("rocky-card");
      viewer.style.flex = "1";
      viewer.setConfig({compact: true, view: "camera"});
      viewer.hass = this.context;
      viewer.addEventListener("back", () => {
        this.rockyViewer = null;
        this.renderRocky();
      });
      this.element("rocky").replaceChildren(viewer);
      return;
    }""")
    subprocess.run(["node", "--input-type=module", "--check"], input=source.encode(), check=True)
for name in ("rocky-face.js", "rocky-card.js"):
    data = (here / name).read_bytes()
    target = www / name
    if not target.exists():
        target.write_bytes(data)
    elif target.read_bytes() != data:
        def renderer(text):
            return [line for line in text.splitlines()[1:] if line.strip()]
        if name == "rocky-face.js" and renderer(target.read_text(encoding="utf-8")) == renderer(data.decode()):
            continue
        raise SystemExit(f"Review existing {target} before replacing it")
if old != source.encode():
    backup = monitor.with_suffix(".before-rocky.js")
    with backup.open("xb") as file:
        file.write(old)
    if monitor.read_bytes() != old:
        raise SystemExit("Monitor changed during deployment")
    monitor.write_bytes(source.encode())
print("Desktop monitor ready")
