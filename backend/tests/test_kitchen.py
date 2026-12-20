import os
import unittest
from unittest.mock import patch

import cv2
import numpy as np
from fastapi.testclient import TestClient

from ingredient_model import features
from main import app
from video import parse_transcript, transcribe


class KitchenTests(unittest.TestCase):
    def test_timestamped_transcript(self):
        result = parse_transcript("00:20 Add onions\n00:00 Heat oil")
        self.assertEqual(result[0], {"timestamp": 0, "text": "Heat oil"})
        self.assertEqual(result[1]["timestamp"], 20)
        with self.assertRaises(ValueError):
            parse_transcript("Heat oil")

    def test_transcribe_uses_configured_region(self):
        with patch.dict(os.environ, {"TRANSCRIBE_PROVIDER": "aws"}), \
                patch("video.BUCKET", "test-bucket"), \
                patch("video.boto3.client") as client_factory:
            client = client_factory.return_value
            client.get_transcription_job.return_value = {
                "TranscriptionJob": {"TranscriptionJobStatus": "FAILED"}
            }
            with self.assertRaisesRegex(RuntimeError, "could not process the video"):
                transcribe("source.mp4", "mp4", "source.mp4")
        client_factory.assert_called_once_with("transcribe", region_name="ap-southeast-2")

    def test_image_features(self):
        image = np.zeros((100, 100, 3), dtype=np.uint8)
        image[:, :, 1] = 150
        vector = features(image)
        self.assertEqual(vector.shape, (144,))
        self.assertTrue(np.isfinite(vector).all())

    def test_workspace_api(self):
        with TestClient(app) as client:
            status = client.get("/api/status")
            self.assertEqual(status.status_code, 200)
            self.assertIn("supported_ingredients", status.json())
            recipes = client.get("/api/recipes").json()
            self.assertTrue(recipes)
            self.assertTrue(recipes[0]["steps"])

    def test_rejects_invalid_image(self):
        with TestClient(app) as client:
            response = client.post("/api/ingredients/identify", files={"image": ("bad.jpg", b"invalid", "image/jpeg")})
            self.assertIn(response.status_code, (400, 503))


if __name__ == "__main__":
    unittest.main()
