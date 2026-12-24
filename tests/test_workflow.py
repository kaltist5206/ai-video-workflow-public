import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from app import app
from workflow.engine import BASE, order, stamp


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.config = json.loads((BASE/"microcourse_workflow_v1.json").read_text(encoding="utf-8"))

    def test_graph(self):
        self.config["nodes"].reverse()
        self.assertEqual(order(self.config)[0]["type"], "storyboard")
        self.config["edges"].append(["check","plan"])
        with self.assertRaises(ValueError):
            order(self.config)
        self.assertEqual(stamp(61.25),"00:01:01,250")

    def test_form(self):
        with tempfile.TemporaryDirectory() as folder:
            config_path = Path(folder)/"quick.json"
            self.config["targets"]["1-2分钟"] = 2
            config_path.write_text(json.dumps(self.config),encoding="utf-8")
            env = dict(OUTPUT_DIR=folder, WORKFLOW_CONFIG=str(config_path),
                       DEEPSEEK_API_KEY="",SEEDREAM_API_URL="",TTS_API_URL="")
            with patch.dict(os.environ,env):
                client = TestClient(app)
                response = client.post("/generate", data=dict(title="会议记录",audience="员工",problem="遗漏待办",
                     steps="记录结论\n核对责任人",video_type="知识讲解",duration="1-2分钟"))
                self.assertEqual(response.status_code,200,response.text)
                report, = Path(folder).glob("*/qa_report.json")
                self.assertTrue(json.loads(report.read_text(encoding="utf-8"))["passed"])
                self.assertEqual(client.get(f"/download/{report.parent.name}/video.mp4").status_code,200)
