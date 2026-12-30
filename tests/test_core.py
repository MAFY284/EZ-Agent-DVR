"""Pruebas unitarias de CCTV Desktop (sin dependencias externas de red)."""
from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cctv import appconfig, autostart, paths, security, updater  # noqa: E402
from cctv.agent import bridge, inventory, rtsp  # noqa: E402
from cctv.agent.bridge import (  # noqa: E402
    BridgeError,
    _migrate_recordings,
    mutate_recording_settings,
    mutate_storage,
    mutate_sync_view,
    mutate_video_decoder,
    video_decoders_from_objects,
)
from cctv.agent.client import AgentAPIError, AgentClient  # noqa: E402
from cctv.viewer_app import kiosk  # noqa: E402
from cctv.version import APP_VERSION  # noqa: E402


class VersionAndUpdaterTests(unittest.TestCase):
    def test_parse_version(self):
        self.assertEqual(updater.parse_version("v1.2.3"), (1, 2, 3))
        self.assertEqual(updater.parse_version("1.0"), (1, 0, 0))
        self.assertEqual(updater.parse_version("v2.0.1-beta"), (2, 0, 1))
        self.assertEqual(updater.parse_version(""), (0,))
        self.assertEqual(updater.parse_version("v1.10.0"), (1, 10, 0))

    def test_is_newer(self):
        self.assertTrue(updater.is_newer("v1.0.1", "1.0.0"))
        self.assertTrue(updater.is_newer("v1.10.0", "1.9.9"))
        self.assertFalse(updater.is_newer("v1.0.0", "1.0.0"))
        self.assertFalse(updater.is_newer("v0.9.9", "1.0.0"))

    def test_pick_asset(self):
        assets = [
            {"name": "EZ-Agent-DVR-1.0.0-Linux.zip", "browser_download_url": "l"},
            {"name": "EZ-Agent-DVR-1.0.0-Windows.zip", "browser_download_url": "w"},
            {"name": "source.tar.gz", "browser_download_url": "s"},
        ]
        self.assertEqual(updater._pick_asset(assets, "linux")["browser_download_url"], "l")
        self.assertEqual(updater._pick_asset(assets, "windows")["browser_download_url"], "w")
        self.assertIsNone(updater._pick_asset([], "linux"))

    def test_inspect_update_zip(self):
        with tempfile.TemporaryDirectory() as td:
            zp = Path(td) / "u.zip"
            with zipfile.ZipFile(zp, "w") as zf:
                zf.writestr("CCTV-Desktop/CCTV-Setup/CCTV-Setup.exe", "x")
                zf.writestr("CCTV-Desktop/CCTV-Viewer/CCTV-Viewer.exe", "y")
            self.assertEqual(updater.inspect_update_zip(zp), "CCTV-Desktop")
            zp2 = Path(td) / "u2.zip"
            with zipfile.ZipFile(zp2, "w") as zf:
                zf.writestr("CCTV-Setup/CCTV-Setup.exe", "x")
            self.assertEqual(updater.inspect_update_zip(zp2), "")
            # ZIP creado con Compress-Archive en Windows (separadores '\')
            zp3 = Path(td) / "u3.zip"
            with zipfile.ZipFile(zp3, "w") as zf:
                zf.writestr("CCTV-Desktop\\CCTV-Setup\\CCTV-Setup.exe", "x")
                zf.writestr("CCTV-Desktop\\CCTV-Viewer\\CCTV-Viewer.exe", "y")
            self.assertEqual(updater.inspect_update_zip(zp3), "CCTV-Desktop")


class RtspTests(unittest.TestCase):
    def test_build_parse_redact(self):
        url = rtsp.build_rtsp_url("192.168.3.16", 554, "stream1", "UserDemo", "p@ss word")
        self.assertIn("UserDemo:p%40ss%20word@192.168.3.16:554/stream1", url)
        u2 = rtsp.build_rtsp_url("192.168.3.16:554", 554, "/stream2")
        self.assertEqual(u2, "rtsp://192.168.3.16:554/stream2")
        parts = rtsp.parse_rtsp_url(url)
        self.assertEqual((parts.host, parts.port, parts.path, parts.username), ("192.168.3.16", 554, "/stream1", "UserDemo"))
        clean = rtsp.redact_url(url)
        self.assertNotIn("p%40ss", clean)
        self.assertNotIn("UserDemo", clean)

    def test_invalid_urls(self):
        for bad in ("", "http://x/y", "rtsp://"):
            with self.assertRaises(ValueError):
                rtsp.parse_rtsp_url(bad)

    def test_probe_closed_port(self):
        ok, msg = rtsp.rtsp_probe("rtsp://127.0.0.1:9/test", timeout=1.0)
        self.assertFalse(ok)
        self.assertIn("127.0.0.1", msg)


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.old_home = os.environ.get("CCTV_DESKTOP_HOME")
        self.old_xdg = os.environ.get("XDG_CONFIG_HOME")
        os.environ["CCTV_DESKTOP_HOME"] = self.td.name
        os.environ["XDG_CONFIG_HOME"] = self.td.name

    def tearDown(self):
        if self.old_home is None:
            os.environ.pop("CCTV_DESKTOP_HOME", None)
        else:
            os.environ["CCTV_DESKTOP_HOME"] = self.old_home
        if self.old_xdg is None:
            os.environ.pop("XDG_CONFIG_HOME", None)
        else:
            os.environ["XDG_CONFIG_HOME"] = self.old_xdg
        self.td.cleanup()

    def test_config_roundtrip_and_secrets(self):
        cfg = appconfig.AppConfig.load(paths.config_file())
        self.assertFalse(cfg.is_configured())
        cfg.api_username = "admin"
        cfg.api_password = "S3cr3t-Cam!"
        cfg.set_cameras([{"oid": 2, "name": "Tapo", "enabled": True, "source": "rtsp"}])
        cfg.set_device_mode(2, "constant")
        cfg.save()
        raw = paths.config_file().read_text(encoding="utf-8")
        self.assertNotIn("S3cr3t-Cam!", raw)
        self.assertIn("api_password_enc", raw)
        cfg2 = appconfig.AppConfig.load(paths.config_file())
        self.assertEqual(cfg2.api_password, "S3cr3t-Cam!")
        self.assertEqual(cfg2.api_username, "admin")
        self.assertEqual(cfg2.enabled_camera_ids(), [2])
        self.assertEqual(cfg2.device_mode(2), "constant")
        self.assertEqual(cfg2.device_mode(99), "detect")
        mode = stat.S_IMODE(paths.config_file().stat().st_mode)
        if os.name != "nt":
            self.assertEqual(mode, 0o600)

    def test_secret_protect_roundtrip(self):
        token = security.protect("hola mundo")
        self.assertTrue(security.is_protected(token))
        self.assertNotIn("hola mundo", token)
        self.assertEqual(security.unprotect(token), "hola mundo")
        self.assertEqual(security.protect(""), "")
        self.assertEqual(security.unprotect(""), "")
        self.assertEqual(security.unprotect("basura"), "")

    def test_autostart_linux(self):
        if not paths.is_linux():
            self.skipTest("solo Linux")
        ok, _ = autostart.set_autostart(True)
        self.assertTrue(ok)
        self.assertTrue(autostart.is_autostart_enabled())
        f = Path(self.td.name) / "autostart" / "cctv-viewer.desktop"
        self.assertTrue(f.exists())
        self.assertIn("cctv.viewer_app.main", f.read_text(encoding="utf-8"))
        ok, _ = autostart.set_autostart(False)
        self.assertTrue(ok)
        self.assertFalse(autostart.is_autostart_enabled())

    def test_read_agent_port(self):
        xml = Path(self.td.name) / "xml"
        xml.mkdir()
        self.assertEqual(paths.read_agent_port(xml), 8090)
        (xml / "current_port.txt").write_text("8123\n", encoding="utf-8")
        self.assertEqual(paths.read_agent_port(xml), 8123)
        (xml / "current_port.txt").write_text("no-valido", encoding="utf-8")
        (xml / "port.txt").write_text("8124", encoding="utf-8")
        self.assertEqual(paths.read_agent_port(xml), 8124)
        (xml / "port.txt").unlink()
        (xml / "config.json").write_text(json.dumps({"ServerPort": 8200}), encoding="utf-8")
        self.assertEqual(paths.read_agent_port(xml), 8200)

    def test_disk_usage_and_labels(self):
        u = paths.disk_usage_info(self.td.name)
        self.assertTrue(u["ok"])
        self.assertGreater(u["total"], 0)
        self.assertGreaterEqual(u["percent"], 0)
        self.assertTrue(paths.drive_label(self.td.name))
        self.assertIn("B", paths.human_bytes(512))


def _sample_objects():
    return {
        "cameras": [
            {
                "id": 2,
                "name": "Tapo C500",
                "directory": "Camera 2",
                "notes": "",
                "settings": {
                    "active": True,
                    "sourceindex": 2,
                    "substream": "rtsp://192.168.3.16:554/stream1",
                    "mainstream": "",
                    "login": "UserDemo",
                    "password": "x",
                    "directoryIndex": 0,
                    "maxframerate": 10,
                    "storagemanagement": {"enabled": False, "maxsize": 1024, "maxage": 72, "archive": False},
                },
                "detector": {"recordmode": 6},
                "recorder": {"maxrecordtime": 900, "quality": 5},
                "gpuNew": {"encoderMethod": "Raw Record"},
            }
        ],
        "UserSettings": {
            "entries": [
                {
                    "userident": "",
                    "Views": json.dumps(
                        [
                            {
                                "name": "0",
                                "ident": "abc",
                                "isLayout": True,
                                "objects": [{"oid": 1, "ot": 2, "position": 1}, {"oid": 2, "ot": 2, "position": 1}],
                            }
                        ]
                    ),
                }
            ]
        },
    }


def _sample_config():
    return {
        "MediaDirectories": [
            {
                "ID": 0,
                "Entry": "/opt/AgentDVR/Media/WebServerRoot/Media/",
                "EnableManagement": False,
                "MaxSize": 1000,
                "MaxAge": 168,
                "Default": False,
            }
        ]
    }


class InventoryAndMutatorTests(unittest.TestCase):
    def test_inventory_parse(self):
        cams = inventory.cameras_from_objects(_sample_objects())
        self.assertEqual(len(cams), 1)
        c = cams[0]
        self.assertEqual(c.oid, 2)
        self.assertEqual(c.name, "Tapo C500")
        self.assertEqual(c.mode, "constant")
        self.assertEqual(c.sub_url, "rtsp://192.168.3.16:554/stream1")
        self.assertEqual(c.main_url, "rtsp://192.168.3.16:554/stream1")
        self.assertEqual(c.display_url(), "rtsp://192.168.3.16:554/stream1")
        self.assertEqual(inventory.view_camera_ids(_sample_objects(), 0), [1, 2])
        st = inventory.storage_from_config(_sample_config(), 0)
        self.assertEqual(st["Entry"], "/opt/AgentDVR/Media/WebServerRoot/Media/")
        self.assertFalse(st["EnableManagement"])
        d = inventory.recording_defaults(cams)
        self.assertEqual(d["segment_minutes"], 15)
        self.assertEqual(d["quality"], 5)

    def test_mutate_recording(self):
        o = _sample_objects()
        c = _sample_config()
        changes = mutate_recording_settings(o, c, segment_seconds=1800, quality=8)
        self.assertEqual(len(changes), 2)
        rec = o["cameras"][0]["recorder"]
        self.assertEqual(rec["maxrecordtime"], 1800)
        self.assertEqual(rec["quality"], 8)
        self.assertEqual(mutate_recording_settings(o, c, segment_seconds=1800, quality=8), [])
        self.assertEqual(mutate_recording_settings(o, c, segment_seconds=600, camera_ids=[99]), [])

    def test_mutate_storage(self):
        o = _sample_objects()
        c = _sample_config()
        changes = mutate_storage(
            o, c, entry="/home/user/Grabaciones", enable_management=True, max_age_hours=168, max_size_mb=20480
        )
        self.assertEqual(len(changes), 3)  # Entry, gestión y tamaño (MaxAge ya era 168)
        d = c["MediaDirectories"][0]
        self.assertTrue(d["Entry"].endswith(("/", "\\")))
        self.assertTrue(d["EnableManagement"])
        self.assertEqual(d["MaxAge"], 168)
        self.assertEqual(d["MaxSize"], 20480)
        self.assertEqual(mutate_storage(o, c, entry="/home/user/Grabaciones", enable_management=True, max_age_hours=168, max_size_mb=20480), [])
        # Desactivar sólo la gestión
        changes = mutate_storage(o, c, enable_management=False, max_age_hours=0, max_size_mb=0)
        self.assertEqual(len(changes), 3)
        self.assertFalse(d["EnableManagement"])

    def test_mutate_video_decoder(self):
        o = _sample_objects()
        c = _sample_config()
        self.assertEqual(video_decoders_from_objects(o)[0]["decoder"], "")
        # Automático no toca nada
        self.assertEqual(mutate_video_decoder(o, c, "auto"), [])
        self.assertEqual(o["cameras"][0]["gpuNew"], {"encoderMethod": "Raw Record"})
        # CPU cambia sólo gpuNew.decoder
        changes = mutate_video_decoder(o, c, "cpu")
        self.assertEqual(len(changes), 1)
        self.assertEqual(o["cameras"][0]["gpuNew"]["decoder"], "CPU")
        self.assertEqual(o["cameras"][0]["gpuNew"]["encoderMethod"], "Raw Record")
        self.assertEqual(o["cameras"][0]["recorder"], {"maxrecordtime": 900, "quality": 5})
        self.assertEqual(mutate_video_decoder(o, c, "cpu"), [])
        # GPU y valores inválidos
        self.assertEqual(len(mutate_video_decoder(o, c, "gpu")), 1)
        self.assertEqual(o["cameras"][0]["gpuNew"]["decoder"], "GPU")
        with self.assertRaises(BridgeError):
            mutate_video_decoder(o, c, "invalido")

    def test_mutate_sync_view(self):
        o = _sample_objects()
        c = _sample_config()
        changes = mutate_sync_view(o, c, [2])
        self.assertEqual(len(changes), 1)
        self.assertEqual(inventory.view_camera_ids(o, 0), [2])
        self.assertEqual(mutate_sync_view(o, c, [2]), [])
        # El resto de campos de la vista se conserva
        views = inventory.get_views(o)
        self.assertEqual(views[0]["ident"], "abc")
        self.assertTrue(views[0]["isLayout"])

    def test_migrate_recordings(self):
        with tempfile.TemporaryDirectory() as td:
            old = Path(td) / "old"
            new = Path(td) / "new"
            (old / "video" / "Camera 2" / "thumbs").mkdir(parents=True)
            (old / "video" / "Camera 2" / "clip1.mkv").write_bytes(b"abc")
            (old / "video" / "Camera 2" / "thumbs" / "t.jpg").write_bytes(b"t")
            (old / "grabs" / "Camera 2").mkdir(parents=True)
            (old / "grabs" / "Camera 2" / "g.jpg").write_bytes(b"g")
            # destino con un archivo en conflicto y otro distinto
            (new / "video" / "Camera 2").mkdir(parents=True)
            (new / "video" / "Camera 2" / "clip1.mkv").write_bytes(b"existente")
            (new / "video" / "Camera 2" / "clip0.mkv").write_bytes(b"old")
            moved = _migrate_recordings(old, new)
            self.assertEqual(set(moved), {"video", "grabs"})
            self.assertTrue((new / "video" / "Camera 2" / "clip0.mkv").exists())
            self.assertTrue((new / "video" / "Camera 2" / "clip1_migrado1.mkv").exists())
            self.assertEqual((new / "video" / "Camera 2" / "clip1.mkv").read_bytes(), b"existente")
            self.assertTrue((new / "video" / "Camera 2" / "thumbs" / "t.jpg").exists())
            self.assertTrue((new / "grabs" / "Camera 2" / "g.jpg").exists())
            self.assertFalse((old / "video").exists())
            self.assertFalse((old / "grabs").exists())


class KioskAndClientTests(unittest.TestCase):
    def test_kiosk_js_and_css(self):
        self.assertIn("#mainControls", kiosk.KIOSK_CSS)
        self.assertIn("#navSystem", kiosk.KIOSK_CSS)
        tick = kiosk.tick_js([2, 5])
        self.assertIn("[2, 5]", tick)
        combo = kiosk.install_and_tick_js([2])
        self.assertIn("__cctvTick", combo)
        self.assertIn("cctv-kiosk-style", combo)
        self.assertIn("welcome to agent dvr", combo)
        self.assertIn("__cctvEnsureAudio", combo)
        self.assertIn("autoplayAudio", combo)
        boot = kiosk.autoplay_bootstrap_js()
        self.assertIn("autoplayAudio", boot)
        self.assertIn("localStorage.setItem", boot)

    def test_appconfig_video_decoder_default(self):
        with tempfile.TemporaryDirectory() as td:
            cfg = appconfig.AppConfig.load(Path(td) / "config.json")
            self.assertEqual(cfg.video["decoder"], "auto")
            self.assertTrue(cfg.viewer["audio"])

    def test_client_error_mapping(self):
        with self.assertRaises(AgentAPIError) as cm:
            AgentClient._check({"error": "Device not found"})
        self.assertIn("Device not found", str(cm.exception))
        with self.assertRaises(AgentAPIError) as cm:
            AgentClient._check({"status": "Command not found"})
        self.assertIn("no admite", str(cm.exception))
        with self.assertRaises(AgentAPIError) as cm:
            AgentClient._check({"error": "System is disarmed"})
        self.assertIn("desarmado", str(cm.exception))
        self.assertEqual(AgentClient._check({"status": "ok"}), {"status": "ok"})
        self.assertEqual(AgentClient._check({"status": "ok", "oid": 2})["oid"], 2)

    def test_client_ping_false_when_down(self):
        c = AgentClient("http://127.0.0.1:9", timeout=0.5)
        self.assertFalse(c.ping(timeout=0.5))


if __name__ == "__main__":
    unittest.main()
