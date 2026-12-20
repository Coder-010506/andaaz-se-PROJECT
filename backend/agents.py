"""Strands specialists for recipe interpretation and cooking guidance."""
import json
import os
import re
from typing import Optional

from pydantic import BaseModel, Field, field_validator

PROVIDER = os.getenv("STRANDS_PROVIDER", "google").strip().lower()


def provider_model_id(provider):
    if provider == "google":
        return os.getenv("STRANDS_MODEL_ID", "").strip() or os.getenv("GEMINI_MODEL_ID", "gemini-3.5-flash-lite").strip()
    if provider == "groq":
        return os.getenv("GROQ_MODEL_ID", "qwen/qwen3.8-27b").strip()
    return ""


def provider_ready(provider):
    key_name = {"google": "GEMINI_API_KEY", "groq": "GROQ_API_KEY"}.get(provider)
    return bool(key_name and provider_model_id(provider) and os.getenv(key_name, "").strip())


UNIT_ALIASES = {
    "g": "g", "kg": "kg", "ml": "ml", "l": "L",
    "tsp": "tsp", "tbsp": "tbsp", "pcs": "pcs",
    "gram": "g", "grams": "g", "gr": "g",
    "kilogram": "kg", "kilograms": "kg",
    "milliliter": "ml", "milliliters": "ml", "millilitre": "ml", "millilitres": "ml",
    "liter": "L", "liters": "L", "litre": "L", "litres": "L",
    "teaspoon": "tsp", "teaspoons": "tsp", "t": "tsp",
    "tablespoon": "tbsp", "tablespoons": "tbsp", "tb": "tbsp",
    "piece": "pcs", "pieces": "pcs", "pc": "pcs", "whole": "pcs",
    "to taste": "to taste",
}


def normalize_unit(unit):
    """Use consistent, readable unit labels without changing ingredient amounts."""
    value = str(unit or "to taste").strip().rstrip(".")
    return UNIT_ALIASES.get(value.casefold(), value)


MODEL_ID = provider_model_id(PROVIDER)
AGENT_ENABLED = provider_ready(PROVIDER)
GROQ_ENABLED = provider_ready("groq")


class ExtractedIngredient(BaseModel):
    name: str
    # Keep numeric bounds out of the provider-facing JSON schema: some model
    # providers reject JSON Schema's exclusiveMinimum keyword.
    amount: Optional[float] = None
    unit: str = "to taste"
    estimated: bool = False

    @field_validator("amount")
    @classmethod
    def amount_must_be_positive(cls, value):
        if value is not None and value <= 0:
            raise ValueError("Ingredient amounts must be greater than zero.")
        return value


class ExtractedStep(BaseModel):
    text: str
    timestamp: Optional[float] = Field(default=None, ge=0)
    frame_index: Optional[int] = Field(default=None, ge=0)
    voice_quote: Optional[str] = None
    sensory_cue: Optional[str] = None
    timer_seconds: Optional[int] = None
    timer_cue: Optional[str] = None


class ExtractedRecipe(BaseModel):
    region: str
    description: str
    main_ingredient: str = Field(min_length=1)
    main_ingredient_weight_g: float
    main_ingredient_weight_estimated: bool = True
    source_servings: Optional[int] = Field(default=None, ge=1, le=40)
    servings: int = Field(default=4, ge=1, le=40)
    minutes: int = Field(default=45, ge=1, le=1440)
    ingredients: list[ExtractedIngredient] = Field(min_length=1)
    steps: list[ExtractedStep] = Field(min_length=1)
    questions: list[str] = Field(default_factory=list)

    @field_validator("main_ingredient_weight_g")
    @classmethod
    def main_ingredient_weight_must_be_positive(cls, value):
        if value <= 0:
            raise ValueError("Main ingredient weight must be greater than zero.")
        return value


class StepTimer(BaseModel):
    timer_seconds: Optional[int] = None
    timer_cue: Optional[str] = None


class StepTimerPlan(BaseModel):
    steps: list[StepTimer]


def make_agent(name, prompt, tools=None, provider=None):
    provider = provider or PROVIDER
    model_id = provider_model_id(provider)
    if not provider_ready(provider):
        raise RuntimeError(f"Configure {provider} model credentials to enable this Strands agent.")
    from strands import Agent
    if provider == "google":
        from strands.models.gemini import GeminiModel
        model = GeminiModel(
            client_args={"api_key": os.environ["GEMINI_API_KEY"].strip()},
            model_id=model_id,
            params={"max_output_tokens": 4096},
        )
    elif provider == "groq":
        from strands.models.openai import OpenAIModel
        model = OpenAIModel(
            client_args={
                "api_key": os.environ["GROQ_API_KEY"].strip(),
                "base_url": "https://api.groq.com/openai/v1",
            },
            model_id=model_id,
        )
    else:
        raise RuntimeError("The selected Strands provider must be 'google' or 'groq'.")
    return Agent(name=name, model=model, system_prompt=prompt, tools=tools or [], callback_handler=None)


def summarize_video(title, transcript, frames):
    """Create an evidence-grounded cooking summary from narration and sampled screenshots."""
    viewer = make_agent("video_understanding", (
        "Create a detailed, ordered cooking summary from timestamped narration and sampled screenshots. "
        "For each stage, explain what the cook says, what the screenshots visibly support, and the "
        "approximate timestamp. Separate direct evidence from inference. Never invent quantities, "
        "ingredients, doneness, or visual details that are not supported. Preserve uncertainties for the recipe agent."
    ))
    content = [{"text": "Recipe title: " + title + "\nTimed transcript:\n" + transcript +
                        "\nSummarize the process in chronological order and call out unclear measurements."}]
    for frame in frames:
        content.extend([{"text": f"Frame {frame['index']} at {frame['timestamp']:.1f}s"},
                        {"image": {"format": "jpeg", "source": {"bytes": frame["bytes"]}}}])
    return str(viewer(content))


def summarize_audio(title, transcript):
    """Summarize spoken cooking instructions without claiming visual evidence."""
    listener = make_agent("audio_understanding", (
        "Create a detailed, chronological cooking summary from this audio transcript alone. Preserve "
        "ingredients, spoken quantities, cooking actions, timings, sensory cues, and uncertainty. "
        "Keep useful Hinglish or Hindi phrases visible in the transcript; do not invent visual evidence, "
        "measurements, or cooking actions that the speaker did not support. Call out unclear phrases."
    ))
    return str(listener([{"text": f"Recipe title: {title}\nTimed audio transcript:\n{transcript}"}]))


def extract_recipe(title, transcript, summary, frames, target_servings, taste_preferences=""):
    """Use the summary to create an editable, target-sized step-by-step recipe."""
    extractor = make_agent("recipe_extraction", (
        "Turn the transcript and evidence-grounded summary into a clear, chronological cooking recipe. "
        "The requested target serving count is authoritative: set servings to that count and adapt "
        "ingredient quantities and step wording for it. Identify the main ingredient and give its "
        "scaled weight in grams or kilograms. If the source serving count is stated or reliably "
        "inferable, record it as source_servings and scale measured ingredients from it. The final "
        "quantities must be for target_servings, not the source yield. Give a practical numeric estimate "
        "for every measurable ingredient even when narration omits a quantity; set estimated=true for "
        "those values. Never return amount=null with a mass or volume unit. Use null only for items that "
        "are genuinely to taste or cannot reasonably be estimated; add a creator question then. When the "
        "source yield is unknown, estimate ordinary home-cooking quantities per target serving, especially "
        "the main ingredient, and mark them as estimates. Return main_ingredient_weight_g as the total "
        "grams required for target_servings; if estimated, set main_ingredient_weight_estimated=true. "
        "Keep the matching ingredient quantity consistent with this weight. Use a practical, consistent unit for each ingredient: "
        "prefer familiar household measures: cups for liquids/bulk ingredients, tsp/tbsp for spices and oil, and count units "
        "with size such as medium for countable produce. For packaged noodles, pasta, and seasoning, use packet counts "
        "when known or reasonably inferable; never invent a package size and state assumptions in the description. "
        "Keep grams/ml for meat, baking, and precision-sensitive ingredients; use g/kg for solid weights where appropriate. "
        "For small household quantities of ground spices, whole spices, "
        "salt, sugar, and cooking oil, prefer tsp or tbsp instead of tiny gram or ml values; use a larger weight or "
        "volume unit for bulk amounts. Keep water and milk in ml or L. Never label a solid weight as a volume or "
        "a liquid volume as a weight. Use only these short forms where applicable: g, kg, ml, L, tsp, tbsp, pcs. "
        "Scale salt, strong spices, oil, and liquid conservatively; never scale cooking time linearly. "
        "Use null for unclear amounts, preserve 'to taste', and add a creator question when quantity or "
        "source yield is too ambiguous to scale safely. Do not fabricate exact measurements. "
        "Write complete sequential beginner-facing steps. Each cooking step names every ingredient and quantity added, "
        "in amounts consistent with the ingredient list, and states order, method, relevant low/medium/high flame, "
        "approximate duration, and an observable cue. Avoid vague phrases like 'remaining ingredients', 'cook until done', "
        "or 'as required' when an ingredient and quantity can be specified. Every non-optional listed ingredient must be "
        "used in a step; never introduce an unlisted ingredient. Explain the addition of packaged tastemaker/seasoning. "
        "Separate preparation from cooking when useful. For each step, set timer_seconds to a practical dish-specific estimate for meaningful roasting, "
        "frying, simmering, boiling, baking, resting, or chilling. Estimate for the given serving count "
        "and cooking method, not with one generic duration. Set it to null for prep-only or brief actions "
        "that should be guided immediately by observation. Add timer_cue as a short visual or sensory cue "
        "to check when the timer ends. A timer is a reminder to check, never proof that food is done. "
        "Preserve a short voice_quote verbatim in the speaker's original script when the narration gives "
        "a useful Hinglish, Hindi, or English phrase; return null if no clear short phrase is available. "
        "Add sensory_cue for an evidence-supported color, gloss, texture, sound, or aroma cue that helps "
        "a beginner know what to look for; return null rather than inventing one. "
        "Honor the cook's taste preferences while keeping the source recipe recognizable. Label or "
        "describe preference-driven changes in the affected instructions. Reference a screenshot frame "
        "only when it supports the step. Make each step actionable and "
        "do not rely on a future live-video check. Avoid unsafe food handling instructions. "
        "Write recipe instructions in clear English. Keep voice_quote verbatim in its original script and language."
    ))
    result = extractor.structured_output(ExtractedRecipe, json.dumps({
        "title": title, "timed_transcript": transcript, "detailed_summary": summary,
        "taste_preferences": taste_preferences,
        "target_servings": target_servings,
        "frames": [{"index": f["index"], "timestamp": f["timestamp"]} for f in frames],
    }))
    recipe = result.model_dump()
    for ingredient in recipe["ingredients"]:
        ingredient["unit"] = normalize_unit(ingredient.get("unit"))
    main_name = recipe["main_ingredient"].strip()
    main_item = next((item for item in recipe["ingredients"] if item["name"].casefold() == main_name.casefold()), None)
    if main_item is None:
        main_item = {"name": main_name, "amount": recipe["main_ingredient_weight_g"], "unit": "g",
                     "estimated": recipe["main_ingredient_weight_estimated"]}
        recipe["ingredients"].insert(0, main_item)
    else:
        main_item.update({"amount": recipe["main_ingredient_weight_g"], "unit": "g",
                          "estimated": recipe["main_ingredient_weight_estimated"]})
    recipe["servings"] = target_servings
    recipe["summary"] = summary
    recipe["taste_preferences"] = taste_preferences
    return recipe


def estimate_step_timers(recipe):
    planner = make_agent("step_timer_planner", (
        "Plan realistic, recipe-specific timer reminders for a beginner cooking this recipe. Use the "
        "dish, ingredients, serving count, exact step text, and neighboring steps. Return one timer entry "
        "for every input step, in the same order. Set timer_seconds to a useful target only for actions "
        "that benefit from waiting, such as roasting, browning, frying, simmering, boiling, baking, or "
        "resting. For preparation and actions that should be monitored continuously, return null. Estimate "
        "durations for the described ingredient amount and method; do not use a fixed time for every dish. "
        "Give timer_cue as one brief thing to look or listen for when the timer ends. Remind the cook to "
        "check doneness and safety cues instead of treating the time as a guarantee."
    ))
    context = {
        "title": recipe.get("title"),
        "servings": recipe.get("servings"),
        "ingredients": recipe.get("ingredients", []),
        "steps": [step.get("text", "") for step in recipe.get("steps", [])],
    }
    result = planner.structured_output(StepTimerPlan, json.dumps(context, ensure_ascii=False))
    timings = result.model_dump().get("steps", [])
    if len(timings) != len(context["steps"]):
        raise ValueError("The timer planner did not return one timer entry per cooking step.")
    for timing in timings:
        seconds = timing.get("timer_seconds")
        if seconds is not None and not 1 <= seconds <= 14400:
            timing["timer_seconds"] = None
    return timings


def answer_question(recipe, step, servings, question, photo_bytes=None):
    checker = make_agent("cooking_step_checker", (
        "Check the cook's report and optional photo against the current recipe step. "
        "Compare the selected flame setting with the current step and explicitly state whether it seems "
        "appropriate, too high, too low, or cannot be judged from the available information. Give one "
        "short reason and a practical adjustment when appropriate. Treat the selected setting as the "
        "cook's report, not as a measurement. Evaluate the cook's report about ingredients, smell, color, "
        "and burning against the "
        "current step. When a photo is provided, describe only visible cues; without one, rely on the "
        "cook's report. Never claim exact flame setting or internal temperature from a photo. Reply with "
        "at most 3 short lines and at most 12 words per line. Use this structure: "
        "Flame: [verdict and adjustment if needed]\nDo: [one immediate action]\nWatch: [one cue or question]. "
        "Skip a line if it adds no useful information. No long explanations, extra safety essay, Markdown, "
        "or asterisk bullets."
    ), provider="groq")
    current_step = recipe["steps"][step]
    compact_recipe = {
        "title": recipe.get("title", ""),
        "main_ingredient": recipe.get("main_ingredient"),
        "servings": servings,
        "taste_preferences": recipe.get("taste_preferences", ""),
        "ingredients": recipe.get("ingredients", []),
        "creator_questions": recipe.get("questions", []),
        "clarifications": recipe.get("clarifications", []),
        "current_step": {"number": step + 1, "instruction": current_step.get("text", "")},
        "previous_step": recipe["steps"][step - 1].get("text") if step > 0 else None,
        "next_step": recipe["steps"][step + 1].get("text") if step + 1 < len(recipe["steps"]) else None,
        "cook_report_and_question": question,
    }
    prompt = json.dumps(compact_recipe, ensure_ascii=False)
    content = [{"text": prompt}]
    if photo_bytes:
        content.append({"image": {"format": "jpeg", "source": {"bytes": photo_bytes}}})
    answer = str(checker(content))
    answer = re.sub(r"(?m)^\s*(?:[*•-]\s+|#{1,6}\s*)", "", answer)
    return answer.replace("**", "").replace("__", "").replace("*", "")


def recognize_ingredient(image):
    from ingredient_model import predict
    return predict(image)
