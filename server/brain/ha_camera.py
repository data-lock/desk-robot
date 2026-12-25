"""Read-only camera listener for a single Home Assistant host."""
import base64
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import os
import threading


def serve(eyes, bind, port, peer, password):
    if not password or not ipaddress.ip_address(bind).is_private or bind == "0.0.0.0":
        raise ValueError("Set a private camera address and password")
    peer = str(ipaddress.IPv4Address(peer))
    auth = b"Basic " + base64.b64encode(("rocky:" + password).encode())

    class Camera(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            self.connection.settimeout(8)
            if self.client_address[0] != peer:
                return self.send_error(403)
            if self.path not in ("/frame", "/stream"):
                return self.send_error(404)
            if not hmac.compare_digest(self.headers.get("Authorization", "").encode(), auth):
                self.send_response(401)
                self.send_header("WWW-Authenticate", 'Basic realm="Rocky"')
                self.end_headers()
                return
            stream = self.path == "/stream"
            frame = eyes.latest()
            if not frame and not stream:
                return self.send_error(503)
            self.send_response(200)
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            if not stream:
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Content-Length", str(len(frame)))
                self.end_headers()
                self.wfile.write(frame)
                return
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.end_headers()
            seq = -1
            try:
                while True:
                    new = eyes.wait_for_new(seq)
                    frame = eyes.latest()
                    if not frame or new == seq:
                        return
                    seq = new
                    self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\n")
                    self.wfile.write(f"Content-Length: {len(frame)}\r\n\r\n".encode())
                    self.wfile.write(frame + b"\r\n")
            except OSError:
                pass

    server = ThreadingHTTPServer((bind, port), Camera)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def start(eyes):
    bind = os.getenv("HA_CAMERA_BIND")
    if bind:
        try:
            return serve(eyes, bind, int(os.getenv("HA_CAMERA_PORT", "8768")),
                         os.getenv("HA_CAMERA_PEER", ""), os.getenv("HA_CAMERA_PASSWORD"))
        except (ValueError, OSError, OverflowError) as exc:
            print(f"Home Assistant camera disabled: {exc}")
