import base64
import os

from openai import APIConnectionError, APIStatusError, OpenAI


class AIServiceError(Exception):
    def __init__(self, user_message, model, status_code=None):
        super().__init__(user_message)
        self.user_message = user_message
        self.model = model
        self.status_code = status_code


def _request_error(exc, model, has_attachment):
    status_code = exc.status_code
    if status_code == 401:
        message = "The AI service credentials are invalid. Please contact the administrator."
    elif status_code == 402:
        message = "The AI service has no available credits. Please contact the administrator."
    elif status_code == 403:
        message = "The AI service account cannot process this request. Please contact the administrator."
    elif status_code == 429:
        message = "The AI service is busy. Please wait a moment and try again."
    elif status_code == 404:
        message = "The configured AI model is unavailable. Please contact the administrator."
    elif status_code == 400 and has_attachment:
        message = "The configured AI model could not process this attachment. Please try another file or contact the administrator."
    elif status_code and status_code >= 500:
        message = "The AI provider is temporarily unavailable. Please try again shortly."
    else:
        message = "The AI provider rejected the request. Please try again or contact the administrator."
    return AIServiceError(message, model, status_code)


def _text_content(content):
    if isinstance(content, str):
        if content:
            yield content
        return

    if isinstance(content, list):
        for part in content:
            text = (
                part.get("text")
                if isinstance(part, dict)
                else getattr(part, "text", None)
            )
            if text:
                yield text


def get_ai_response(
    user_message,
    history=None,
    image_data_url=None,
    image_data_urls=None,
    audio_data=None,
    audio_format=None,
    audio_data_list=None,
    attachment_present=False,
):
    all_images = list(image_data_urls or [])
    if image_data_url and image_data_url not in all_images:
        all_images.insert(0, image_data_url)

    all_audio = list(audio_data_list or [])
    if audio_data:
        all_audio.insert(0, {"data": audio_data, "format": audio_format})

    has_attachment = bool(all_images or all_audio or attachment_present)
    if all_audio:
        model = os.getenv(
            "OPENROUTER_AUDIO_MODEL",
            "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
        )
    elif all_images:
        model = os.getenv(
            "OPENROUTER_VISION_MODEL",
            "nvidia/nemotron-3.5-super-vl:free",
        )
    else:
        model = os.getenv("OPENROUTER_MODEL", "openrouter/free")

    api_key = os.getenv("OPENROUTER_API_KEY")
    if not api_key:
        raise AIServiceError(
            "The AI service is not configured. Please contact the administrator.",
            model,
        )

    client = OpenAI(
        base_url="https://openrouter.ai/api/v1",
        api_key=api_key,
        timeout=120.0,
        max_retries=2,
    )
    messages = [
        {
            "role": "system",
            "content": (
                "You are a helpful AI assistant. "
                "Provide clear and accurate answers. "
                "Respond in the user's language. "
                "Use previous conversation messages "
                "to understand the context."
            ),
        }
    ]
    if history:
        messages.extend(history)

    user_content = [{"type": "text", "text": user_message}]
    for img_url in all_images:
        user_content.append({
            "type": "image_url",
            "image_url": {"url": img_url},
        })
    for audio in all_audio:
        user_content.append({
            "type": "input_audio",
            "input_audio": {
                "data": base64.b64encode(audio["data"]).decode("ascii"),
                "format": audio["format"],
            },
        })

    messages.append({
        "role": "user",
        "content": user_content if all_images or all_audio else user_message,
    })

    response = None
    try:
        response = client.chat.completions.create(
            model=model,
            messages=messages,
            max_tokens=3072,
            stream=True,
        )
        for chunk in response:
            if chunk.choices:
                content = chunk.choices[0].delta.content
                yield from _text_content(content)
    except APIStatusError as exc:
        raise _request_error(exc, model, has_attachment) from exc
    except APIConnectionError as exc:
        raise AIServiceError(
            "The AI provider could not be reached. Check the server connection and try again.",
            model,
        ) from exc
    finally:
        if response is not None:
            response.close()
