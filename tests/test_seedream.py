import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from workflow.providers import image_generate


class SeedreamTests(unittest.IsolatedAsyncioTestCase):
    async def test_ark_base_and_complete_endpoint(self):
        base = "https://ark.cn-beijing.volces.com/api/v3"
        endpoint = base + "/images/generations"

        def respond(request):
            if request.method == "POST":
                self.assertEqual(str(request.url), endpoint)
                self.assertEqual(json.loads(request.content)["model"], "test-model")
                return httpx.Response(200, json={"data": [{"url": "https://example.org/image"}]})
            return httpx.Response(200, content=b"image-test")

        for address in (base, base + "/", endpoint):
            with self.subTest(address=address), tempfile.TemporaryDirectory() as folder:
                client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
                settings = dict(SEEDREAM_API_URL=address, SEEDREAM_API_KEY="test", SEEDREAM_MODEL="test-model")
                with patch.dict(os.environ, settings), patch("workflow.providers.httpx.AsyncClient", return_value=client):
                    result = await image_generate("example", Path(folder)/"image.png")
                    self.assertEqual(result.read_bytes(), b"image-test")
