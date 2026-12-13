"""Local creative workflow checks; no logins, media uploads or AI calls."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import hubtest  # noqa: E402,F401
import agents  # noqa: E402

PRODUCER = "creative-producer"
EXPECTED = {
    "video-storyboard", "video-edit-delivery", "presentation-storytelling",
    "visual-creative-kit", "web-design-studio", "web-ui-audit",
}


class CreativeRegistryTests(unittest.TestCase):
    def test_producer_shows_only_assigned_work_and_six_skills(self):
        with tempfile.TemporaryDirectory() as directory:
            hub = Path(directory)
            (hub / "agents").mkdir()
            row, = [row for row in json.loads((ROOT / "agents/office.json").read_text(encoding="utf8"))
                    if row["id"] == PRODUCER]
            self.assertEqual(row["activation"], "stage")
            self.assertNotIn("schedule", row)
            (hub / "agents/office.json").write_text(json.dumps([row], ensure_ascii=False), encoding="utf8")
            shutil.copyfile(ROOT / "agents/creative-producer.md", hub / "agents/creative-producer.md")
            for name in EXPECTED:
                path = Path("skills") / name / "SKILL.md"
                (hub / path).parent.mkdir(parents=True)
                shutil.copyfile(ROOT / path, hub / path)
            (hub / "tasks").mkdir()
            for task, who, status in [
                ("T-9001", PRODUCER, "RUNNING"), ("T-9002", "developer", "RUNNING"),
                ("T-9003", PRODUCER, "COMPLETED"),
            ]:
                (hub / "tasks" / f"{task}-fixture.md").write_text(
                    f"---\nid: {task}\ntitle: Fixture\nstatus: {status}\nassignee: {who}\n---\n",
                    encoding="utf8")
            result, = agents.build(hub)["agents"]
            self.assertEqual(result["id"], PRODUCER)
            self.assertEqual({skill["name"] for skill in result["skills"]}, EXPECTED)
            self.assertEqual([task["id"] for task in result["tasks"]["open"]], ["T-9001"])
            self.assertEqual({task["id"] for task in result["tasks"]["recent"]}, {"T-9001", "T-9003"})
            self.assertEqual(result["auto"], [])


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg stack unavailable")
class LocalMediaSmokeTests(unittest.TestCase):
    def run_ok(self, args):
        result = subprocess.run(args, capture_output=True, encoding="utf-8",
                                errors="replace", timeout=40)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_mp4_render_with_audio_and_timed_russian_captions(self):
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            srt = tmp / "captions.srt"
            srt.write_text("1\n00:00:00,400 --> 00:00:02,500\nПроверка субтитров\n",
                           encoding="utf8")
            out = str(tmp / "fixture.mp4")
            self.run_ok(["ffmpeg", "-v", "error", "-nostdin", "-f", "lavfi", "-i",
                         "color=c=0x102b28:s=640x360:r=24:d=3", "-f", "lavfi", "-i",
                         "sine=frequency=440:sample_rate=48000:duration=3", "-i", str(srt),
                         "-vf", "drawbox=x=50:y=130:w=300:h=30:color=0xf2bd73:t=fill:enable='gte(t,1)'",
                         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                         "-c:s", "mov_text", "-metadata:s:s:0", "language=rus", out])
            probe = json.loads(self.run_ok(["ffprobe", "-v", "error", "-show_streams",
                                            "-show_format", "-of", "json", out]))
            tracks = {stream["codec_type"]: stream for stream in probe["streams"]}
            self.assertEqual(set(tracks), {"video", "audio", "subtitle"})
            self.assertEqual((tracks["video"]["width"], tracks["video"]["height"]), (640, 360))
            self.assertEqual(tracks["audio"]["codec_name"], "aac")
            self.assertEqual(tracks["subtitle"]["tags"]["language"], "rus")
            self.assertAlmostEqual(float(probe["format"]["duration"]), 3, delta=0.15)
            captions = self.run_ok(["ffmpeg", "-v", "error", "-i", out, "-map", "0:s:0",
                                    "-f", "srt", "-"])
            self.assertIn("00:00:00,400 --> 00:00:02,500", captions)
            self.assertIn("Проверка субтитров", captions)
            self.run_ok(["ffmpeg", "-v", "error", "-xerror", "-i", out, "-map", "0:v:0",
                         "-map", "0:a:0", "-f", "null", "-"])
