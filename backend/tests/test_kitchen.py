import io
import json
import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import cv2
import numpy as np
from fastapi.testclient import TestClient

from ingredient_model import features
from main import app
import storage
import video


class KitchenTests(unittest.TestCase):
    def setUp(self):
        self.transcribe_client = MagicMock()
        self.s3 = MagicMock()
        self.store_patch = patch.object(video, "store")
        self.store_mock = self.store_patch.start()
        self.store_mock.s3 = self.s3
        self.bucket_patch = patch.object(video, "BUCKET", "test-bucket")
        self.bucket_patch.start()
        self.client_patch = patch("video.boto3.client", return_value=self.transcribe_client)
        self.client_patch.start()
        self.urlopen_patch = patch("video.urllib.request.urlopen")
        self.urlopen = self.urlopen_patch.start()
        self.urlopen.return_value.__enter__.return_value = io.BytesIO(json.dumps({"results": {"items": [
            {"type": "pronunciation", "start_time": "1.25", "alternatives": [{"content": "Add"}]},
            {"type": "pronunciation", "start_time": "1.8", "alternatives": [{"content": "onions"}]},
            {"type": "punctuation", "alternatives": [{"content": "."}]},
        ]}}).encode())
        self.transcribe_client.get_transcription_job.return_value = {"TranscriptionJob": {
            "TranscriptionJobStatus": "COMPLETED", "Transcript": {"TranscriptFileUri": "https://mock/transcript"}}}

    def tearDown(self):
        for p in (self.store_patch, self.bucket_patch, self.client_patch, self.urlopen_patch): p.stop()

    def test_video_aws_transcription_and_timestamped_result(self):
        with patch.dict(os.environ, {"TRANSCRIBE_PROVIDER": "aws"}):
            result = video.transcribe("job/source.mp4", "mp4", "unused")
        self.assertEqual(result, [{"timestamp": 1.25, "text": "Add onions."}])
        self.transcribe_client.start_transcription_job.assert_called_once()
        self.assertEqual(self.transcribe_client.start_transcription_job.call_args.kwargs["Media"]["MediaFileUri"], "s3://test-bucket/job/source.mp4")

    def test_audio_recipe_uses_aws_and_hands_timed_transcript_to_agents(self):
        with tempfile.NamedTemporaryFile(suffix=".mp3") as media, patch.dict(os.environ, {"TRANSCRIBE_PROVIDER": "aws"}), \
                patch.object(video, "summarize_audio", return_value="summary"), \
                patch.object(video, "extract_recipe", return_value={"steps": []}) as extract:
            video.process_audio("abc", "Dish", media.name, "mp3")
        self.assertIn("1.2s: Add onions.", extract.call_args.args[1])
        self.assertEqual(video.store.put.call_args.args[0], "job#abc")

    def test_cooking_audio_upload_uri_and_cleanup(self):
        with patch.dict(os.environ, {"TRANSCRIBE_PROVIDER": "aws"}):
            self.assertEqual(video.transcribe_audio_upload(b"audio-bytes", "note.mp3"), "Add onions.")
        key = self.store_mock.save_media.call_args.args[0]
        self.assertEqual(self.store_mock.save_media.call_args.args[1], b"audio-bytes")
        self.assertTrue(key.startswith("temporary/audio-notes/"))
        self.assertEqual(self.transcribe_client.start_transcription_job.call_args.kwargs["Media"]["MediaFileUri"], f"s3://test-bucket/{key}")
        self.s3.delete_object.assert_called_once_with(Bucket="test-bucket", Key=key)

    def test_transcribe_failure(self):
        self.transcribe_client.get_transcription_job.return_value = {"TranscriptionJob": {"TranscriptionJobStatus": "FAILED", "FailureReason": "bad media"}}
        with self.assertRaisesRegex(RuntimeError, "bad media"):
            video.transcribe("a.mp4", "mp4")

    def test_missing_bucket_and_s3_upload_error(self):
        with patch.object(video, "BUCKET", ""):
            with self.assertRaisesRegex(ValueError, "ANDAAZ_S3_BUCKET"):
                video.transcribe("a.mp4", "mp4")
            with self.assertRaisesRegex(ValueError, "ANDAAZ_S3_BUCKET"):
                video.transcribe_audio_upload(b"x", "x.mp3")
        self.store_mock.save_media.side_effect = OSError("denied")
        with patch.dict(os.environ, {"TRANSCRIBE_PROVIDER": "aws"}):
            with self.assertRaises(OSError): video.transcribe_audio_upload(b"x", "x.mp3")
        self.transcribe_client.start_transcription_job.assert_not_called()

    def test_dynamodb_schema_compatibility(self):
        table = MagicMock()
        dbstore = storage.Store.__new__(storage.Store)
        dbstore.table, dbstore.s3 = table, None
        dbstore.put("recipe#x", {"id": "x"})
        table.put_item.assert_called_once_with(Item={"pk": "recipe#x", "data": '{"id": "x"}'})

    def test_timestamped_transcript_parser(self):
        self.assertEqual(video.parse_transcript("00:20 Add onions\n00:00 Heat oil")[0], {"timestamp": 0, "text": "Heat oil"})
        with self.assertRaises(ValueError): video.parse_transcript("Heat oil")

    def test_image_features(self):
        image = np.zeros((100, 100, 3), dtype=np.uint8); image[:, :, 1] = 150
        vector = features(image)
        self.assertEqual(vector.shape, (144,)); self.assertTrue(np.isfinite(vector).all())

    def test_workspace_api(self):
        with TestClient(app) as client:
            status = client.get("/api/status")
            self.assertEqual(status.status_code, 200); self.assertIn("supported_ingredients", status.json())

    def test_rejects_invalid_image(self):
        with TestClient(app) as client:
            response = client.post("/api/ingredients/identify", files={"image": ("bad.jpg", b"invalid", "image/jpeg")})
            self.assertIn(response.status_code, (400, 503))


if __name__ == "__main__": unittest.main()
