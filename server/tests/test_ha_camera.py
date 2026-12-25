import base64
from http.client import HTTPConnection

from brain import ha_camera
from brain.eyes import Eyes


def test_camera_access_and_frames():
    eyes = Eyes()
    srv = ha_camera.serve(eyes, "127.0.0.1", 0, "127.0.0.1", "test")
    headers = {"Authorization": "Basic " + base64.b64encode(b"rocky:test").decode()}

    def get(path, auth=headers):
        conn = HTTPConnection(*srv.server_address, timeout=3)
        conn.request("GET", path, headers=auth)
        return conn.getresponse()

    try:
        assert get("/status").status == 404
        assert get("/frame", {}).status == 401
        assert get("/stream", {"Authorization": "Basic wrong"}).status == 401
        assert get("/frame").status == 503
        eyes.push_frame(b"frame1")
        assert get("/frame").read() == b"frame1"
        with get("/stream") as stream:
            for n in (1, 2):
                if n == 2:
                    eyes.push_frame(b"frame2")
                assert stream.readline() == b"--frame\r\n"
                assert stream.readline() == b"Content-Type: image/jpeg\r\n"
                assert stream.readline() == b"Content-Length: 6\r\n"
                assert stream.readline() == b"\r\n"
                assert stream.readline() == f"frame{n}\r\n".encode()
    finally:
        srv.shutdown()
        srv.server_close()
