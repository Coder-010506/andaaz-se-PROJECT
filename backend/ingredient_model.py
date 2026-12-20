"""Groq vision-powered ingredient identification for the scanner."""
import base64
import json
import os
import urllib.error
import urllib.request

import cv2
import numpy as np

MODEL_ID = os.getenv("GROQ_MODEL_ID", "qwen/qwen3.8-27b").strip()
SUPPORTED_LABELS = [
    "Apple", "Asafoetida", "Banana", "Bay leaf", "Beetroot", "Bell pepper", "Coffee powder",
    "Black cardamom", "Black pepper", "Broccoli", "Cabbage", "Caraway seeds",
    "Carrot", "Cauliflower", "Chilli Pepper", "Cinnamon", "Cloves", "Cooking oil",
    "Coriander seeds", "Corn", "Cubeb Pepper", "Cucumber", "Cumin", "Dry Red Chili",
    "Dry ginger", "Eggplant", "Fennel seeds", "Fenugreek seeds", "Garlic", "Garam masala", "Ginger", "Grapes",
    "Green cardamom", "Jalapeno", "Kiwi", "Lemon", "Lettuce", "Mace", "Mango",
    "Nutmeg", "Onion", "Orange", "Paprika", "Pear", "Peas", "Pineapple",
    "Pomegranate", "Poppy seeds", "Potato", "Radish", "Salt", "Soybeans",
    "Spinach", "Star anise", "Stone flowers", "Sugar", "Sweet Potato", "Tea leaves", "Tea powder", "Tomato",
    "Instant coffee",
    "Turmeric", "Mustard seeds", "Red chili powder", "Turnip", "Watermelon",
]
LABEL_LOOKUP = {label.casefold(): label for label in SUPPORTED_LABELS}
LABEL_LOOKUP.update({
    "capsicum": "Bell pepper", "sweetcorn": "Corn", "maize": "Corn",
    "chili pepper": "Chilli Pepper", "chilli": "Chilli Pepper",
    "red chili": "Dry Red Chili", "red chilli": "Dry Red Chili",
    "cumin seeds": "Cumin", "coriander": "Coriander seeds",
    "coriander seed": "Coriander seeds", "cardamom": "Green cardamom",
    "black peppercorn": "Black pepper", "sugarcane sugar": "Sugar",
    "soy bean": "Soybeans", "soy beans": "Soybeans", "sweet potato": "Sweet Potato",
    "dry red chilli": "Dry Red Chili", "red chili powder": "Red chili powder",
    "red chilli powder": "Red chili powder", "turmeric powder": "Turmeric",
    "methi": "Fenugreek seeds", "fenugreek": "Fenugreek seeds",
    "mustard seed": "Mustard seeds", "olive oil": "Cooking oil",
    "vegetable oil": "Cooking oil", "sunflower oil": "Cooking oil",
    "mustard oil": "Cooking oil", "coconut oil": "Cooking oil",
    "brown sugar": "Sugar", "white sugar": "Sugar", "table salt": "Salt",
    "coffee": "Coffee powder", "coffee grounds": "Coffee powder", "ground coffee": "Coffee powder",
    "instant coffee powder": "Instant coffee", "tea": "Tea leaves", "black tea": "Tea leaves",
    "ground tea": "Tea powder", "tea dust": "Tea powder", "tea powder": "Tea powder",
})
API_URL = "https://api.groq.com/openai/v1/chat/completions"


def _image_jpeg(image: np.ndarray) -> bytes:
    height, width = image.shape[:2]
    scale = min(1.0, 1024 / max(height, width))
    if scale < 1:
        image = cv2.resize(image, (round(width * scale), round(height * scale)), interpolation=cv2.INTER_AREA)
    ok, encoded = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 88])
    if not ok:
        raise ValueError("Could not prepare the image for recognition.")
    return encoded.tobytes()


def _parse_response(raw: str) -> list[dict]:
    value = json.loads(raw.strip().removeprefix("```json").removesuffix("```").strip())
    if not isinstance(value, dict):
        return []
    candidates = value.get("predictions")
    if not isinstance(candidates, list):
        candidates = [value]
    result, seen = [], set()
    for item in candidates[:3]:
        if not isinstance(item, dict):
            continue
        text = str(item.get("label", "")).strip()
        label = LABEL_LOOKUP.get(text.casefold())
        if not label or label in seen:
            continue
        score = item.get("confidence", 0.0)
        try:
            confidence = max(0.0, min(1.0, float(score)))
        except (TypeError, ValueError):
            confidence = 0.0
        if confidence < 0.4:
            continue
        form = str(item.get("form", "unknown")).strip().casefold()
        if form not in {"powder", "ground", "whole", "fresh", "sliced", "liquid", "paste", "granules", "unknown"}:
            form = "unknown"
        raw_cue = item.get("visual_cue")
        visual_cue = " ".join(raw_cue.split())[:100] if isinstance(raw_cue, str) else ""
        result.append({"label": label, "confidence": confidence, "form": form, "visual_cue": visual_cue})
        seen.add(label)
    return result


def predict(image: np.ndarray) -> list[dict]:
    api_key = os.getenv("GROQ_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GROQ_API_KEY is not configured.")

    prompt = (
        "Identify the single main ingredient visible in this photo. Choose only from this exact list: "
        + ", ".join(SUPPORTED_LABELS)
        + ". Compare the closest candidates using visible color, texture (fine powder, coarse granules, "
        "seeds, or fibrous surface), and shape. Identify the presentation form as one of powder, ground, "
        "whole, fresh, sliced, liquid, paste, granules, or unknown. For powders only, return a very short "
        "visual_cue (maximum 10 words) that helps distinguish the closest powders using visible color, "
        "particle shape, and texture. For non-powders set visual_cue to an empty string. Return JSON only "
        "as {\"predictions\":[{\"label\":\"exact label\","
        "\"confidence\":0.0,\"form\":\"powder|ground|whole|fresh|sliced|liquid|paste|granules|unknown\","
        "\"visual_cue\":\"short visible texture and color\"}]}, with up to 3 distinct matches. "
        "Confidence is a relative visual match score from 0 to 1, not a probability. If the photo is "
        "unclear, shows a mixed dish, or the item cannot be distinguished, return {\"predictions\":[]}. "
        "Distinguish ground spice powders from whole spices when visible. Coffee powder often has more "
        "uniform brown grounds or granules, while tea powder or tea leaves may show leaf-like fragments "
        "or irregular dark particles; these can overlap, so show coffee and tea as close alternatives when "
        "the image is ambiguous instead of claiming certainty. Salt, sugar, and clear cooking "
        "oils can look alike; do not guess those from appearance alone unless the image clearly shows the "
        "ingredient itself."
    )
    image_data = base64.b64encode(_image_jpeg(image)).decode("ascii")
    body = {
        "model": MODEL_ID,
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + image_data}},
        ]}],
        "temperature": 0.1,
        "max_tokens": 256,
        "response_format": {"type": "json_object"},
    }
    request = urllib.request.Request(
        API_URL,
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Authorization": "Bearer " + api_key,
            # urllib's default Python-urllib/<version> signature is rejected by
            # the Cloudflare edge in some environments (403, error code 1010).
            "User-Agent": "AndaazSe/1.0 (ingredient-scanner)",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=25) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")[:800]
        raise RuntimeError(f"Groq returned HTTP {error.code}: {detail}") from error
    except urllib.error.URLError as error:
        raise RuntimeError("Groq could not be reached. Check the internet connection.") from error

    text = payload.get("choices", [{}])[0].get("message", {}).get("content", "")
    return _parse_response(text) if isinstance(text, str) and text else []
