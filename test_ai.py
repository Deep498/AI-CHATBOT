
import os
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv(override=True)

client = OpenAI(
    base_url="https://openrouter.ai/api/v1",
    api_key=os.environ["OPENROUTER_API_KEY"],
    timeout=120.0
)

response = client.chat.completions.create(
    model=os.environ["OPENROUTER_MODEL"],
    messages=[
        {
            "role": "user",
            "content": "Explain Artificial Intelligence in 3 sentences."
        }
    ],
    max_tokens=2048
)

choice = response.choices[0]

print("Model:", response.model)
print("Finish Reason:", choice.finish_reason)
print("AI Response:", choice.message.content)

if not choice.message.content:
    print("Response Details:")
    print(choice.message.model_dump_json(indent=2))
