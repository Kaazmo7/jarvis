import asyncio
import base64
import io
from functools import lru_cache

from config import get_settings

_NOT_INSTALLED = (
    "Image generation is not available — torch/diffusers are not installed. "
    "Run: pip install torch diffusers transformers accelerate"
)


@lru_cache(maxsize=1)
def _pipeline():
    import torch
    from diffusers import AutoPipelineForText2Image

    cuda = torch.cuda.is_available()
    pipe = AutoPipelineForText2Image.from_pretrained(
        get_settings().image_gen_model,
        torch_dtype=torch.float16 if cuda else torch.float32,
    )
    return pipe.to("cuda" if cuda else "cpu")


def _generate_image(prompt: str) -> str:
    try:
        import torch  # noqa: F401 — availability probe before loading the pipeline
    except ImportError:
        return _NOT_INSTALLED
    model_name = get_settings().image_gen_model
    # Turbo models are distilled for single-step, no-CFG inference; standard SD
    # needs the usual step count and guidance.
    if "turbo" in model_name.lower():
        steps, guidance = 1, 0.0
    else:
        steps, guidance = 25, 7.5
    image = _pipeline()(prompt, num_inference_steps=steps, guidance_scale=guidance).images[0]
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()


async def generate_image(prompt: str) -> str:
    return await asyncio.to_thread(_generate_image, prompt)
