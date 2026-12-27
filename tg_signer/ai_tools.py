import base64
import json
import os
import pathlib
from typing import TYPE_CHECKING, Union

import json_repair
from typing_extensions import Optional, Required, TypedDict

if TYPE_CHECKING:
    from openai import AsyncOpenAI  # 在性能弱的机器上导入openai包实在有些慢

from tg_signer.utils import UserInput, print_to_user

DEFAULT_MODEL = "gpt-4o"


def encode_image(image: bytes):
    return base64.b64encode(image).decode("utf-8")


class OpenAIConfig(TypedDict, total=False):
    api_key: Required[str]
    base_url: Optional[str]
    model: Optional[str]


class OpenAIConfigManager:
    def __init__(self, workdir: Union[str, pathlib.Path]):
        self.workdir = pathlib.Path(workdir)

    def get_config_file(self) -> pathlib.Path:
        return self.workdir / ".openai_config.json"

    def has_env_config(self):
        return bool(os.environ.get("OPENAI_API_KEY"))

    def has_config(self) -> bool:
        return self.has_env_config() and bool(self.load_file_config())

    def load_file_config(self) -> Optional[dict]:
        config_file = self.get_config_file()
        if config_file.exists():
            with open(config_file, "r", encoding="utf-8") as fp:
                c = json.load(fp)
            # 简单验证必需字段
            if "api_key" in c:
                return c
        return None

    def save_config(self, api_key: str, base_url: str = None, model: str = None):
        config_file = self.get_config_file()
        config = OpenAIConfig(api_key=api_key, base_url=base_url, model=model)
        with open(config_file, "w", encoding="utf-8") as fp:
            json.dump(config, fp, ensure_ascii=False, indent=2)

    def load_config(self) -> Optional[OpenAIConfig]:
        # 环境变量优先
        if self.has_env_config():
            return OpenAIConfig(
                api_key=os.environ["OPENAI_API_KEY"],
                base_url=os.environ.get("OPENAI_BASE_URL"),
                model=os.environ.get("OPENAI_MODEL", DEFAULT_MODEL),
            )
        return self.load_file_config()

    def ask_for_config(self):
        print_to_user("开始配置OpenAI API并保存至本地。")
        input_ = UserInput()
        api_key = input_("请输入 OPENAI_API_KEY: ").strip()
        while not api_key:
            print_to_user("API Key不能为空！")
            api_key = input_("请输入 OPENAI_API_KEY: ").strip()

        base_url = (
            input_(
                "请输入 OPENAI_BASE_URL (可选，直接回车使用默认OpenAI地址): "
            ).strip()
            or None
        )
        model = (
            input_(
                f"请输入 OPENAI_MODEL (可选，直接回车使用默认模型({DEFAULT_MODEL})): "
            ).strip()
            or None
        )
        self.save_config(api_key, base_url=base_url, model=model)
        print_to_user("OpenAI配置已保存。")
        return self.load_config()


def get_openai_client(
    api_key: str = None,
    base_url: str = None,
    **kwargs,
) -> Optional["AsyncOpenAI"]:
    from openai import AsyncOpenAI, OpenAIError

    try:
        return AsyncOpenAI(api_key=api_key, base_url=base_url, **kwargs)
    except OpenAIError:
        return None


class AITools:
    def __init__(self, cfg: OpenAIConfig):
        self.client = get_openai_client(
            api_key=cfg["api_key"], base_url=cfg.get("base_url")
        )
        self.default_model = cfg.get("model") or DEFAULT_MODEL

    async def choose_option_by_image(
        self,
        image: bytes,
        query: str,
        options: list[tuple[int, str]],
        client: "AsyncOpenAI" = None,
        model: str = None,
        temperature: Optional[float] = None,
        sys_prompt: Optional[str] = None,
    ) -> int:
        instruction = (
            (sys_prompt or "").strip()
            or "你是一个**图片识别助手**，可以根据提供的图片和问题选择出**唯一正确**的选项，如果你觉得每个都不对，也要给出一个你认为最符合的答案。"
        )
        sys_prompt = (
            f"{instruction}\n\n"
            '请只输出 JSON，例如 {"option": 0, "reason": "选择原因"}。'
            "option 是从 0 开始的整数选项序号，reason 限 30 字以内。"
        )
        client = client or self.client
        model = model or self.default_model
        text_query = f"问题为：{query}, 选项为：{json.dumps(options)}。"
        messages = [
            {"role": "system", "content": sys_prompt},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": text_query},
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": f"data:image/jpeg;base64,{encode_image(image)}"
                        },
                    },
                ],
            },
        ]
        create_kwargs = {
            "messages": messages,
            "model": model,
            "response_format": {"type": "json_object"},
            "stream": False,
        }
        if temperature is not None:
            create_kwargs["temperature"] = temperature
        # noinspection PyTypeChecker
        completion = await client.chat.completions.create(**create_kwargs)
        message = completion.choices[0].message
        result = json_repair.loads(message.content)
        return int(result["option"])

    async def choose_options_by_image(
        self,
        image: bytes,
        query: str,
        options: list[tuple[int, str]],
        client: "AsyncOpenAI" = None,
        model: str = None,
        temperature: Optional[float] = None,
        sys_prompt: Optional[str] = None,
    ) -> list[int]:
        custom_instruction = (sys_prompt or "").strip()
        base_prompt = (
            "You solve Telegram bot visual or text verification challenges. "
            "Use the image, caption, and button options to decide which button(s) "
            "must be clicked, in exact order. Challenges may ask to complete a poem, "
            "idiom, phrase, math result, or image question. Return JSON only: "
            '{"options":[1],"reason":"short reason"}. '
            "The options field must be a list of option indexes starting at 1. "
            "If only one click is needed, return a one-item list."
        )
        sys_prompt = (
            f"{custom_instruction}\n\n{base_prompt}"
            if custom_instruction
            else base_prompt
        )
        client = client or self.client
        model = model or self.default_model
        text_query = (
            f"Question/caption:\n{query}\n\n"
            f"Button options in row order:\n{json.dumps(options, ensure_ascii=False)}"
        )
        messages = [
            {"role": "system", "content": sys_prompt},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": text_query},
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": f"data:image/jpeg;base64,{encode_image(image)}"
                        },
                    },
                ],
            },
        ]
        create_kwargs = {
            "messages": messages,
            "model": model,
            "response_format": {"type": "json_object"},
            "stream": False,
        }
        if temperature is not None:
            create_kwargs["temperature"] = temperature
        completion = await client.chat.completions.create(**create_kwargs)
        result = json_repair.loads(completion.choices[0].message.content)
        raw_options = result.get("options")
        if raw_options is None:
            raw_options = [result.get("option")]
        if not isinstance(raw_options, list):
            raw_options = [raw_options]
        selected: list[int] = []
        for item in raw_options:
            try:
                selected.append(int(item))
            except (TypeError, ValueError):
                continue
        return selected

    async def extract_text_by_image(
        self,
        image: bytes,
        query: str = "",
        client: "AsyncOpenAI" = None,
        model: str = None,
        temperature: Optional[float] = None,
        sys_prompt: Optional[str] = None,
    ) -> str:
        sys_prompt = (
            (sys_prompt or "").strip()
            or "You are an OCR assistant. Extract the most relevant text from the image. Return plain text only, no markdown, no explanation."
        )
        client = client or self.client
        model = model or self.default_model
        text_query = query or "Extract the key text from this image."
        messages = [
            {"role": "system", "content": sys_prompt},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": text_query},
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": f"data:image/jpeg;base64,{encode_image(image)}"
                        },
                    },
                ],
            },
        ]
        create_kwargs = {
            "messages": messages,
            "model": model,
            "stream": False,
        }
        if temperature is not None:
            create_kwargs["temperature"] = temperature
        completion = await client.chat.completions.create(**create_kwargs)
        return (completion.choices[0].message.content or "").strip()

    async def calculate_problem(
        self,
        query: str,
        sys_prompt: Optional[str] = None,
        client: "AsyncOpenAI" = None,
        model: str = None,
        temperature: Optional[float] = None,
    ) -> str:
        sys_prompt = (
            (sys_prompt or "").strip()
            or "你是一个**答题助手**，可以根据用户的问题给出正确的回答，只需要回复答案，不要解释，不要输出任何其他内容。"
        )
        model = model or self.default_model
        client = client or self.client
        text = f"问题是: {query}\n\n只需要给出答案，不要解释，不要输出任何其他内容。The answer is:"
        create_kwargs = {
            "messages": [
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": text},
            ],
            "model": model,
            "stream": False,
        }
        if temperature is not None:
            create_kwargs["temperature"] = temperature
        # noinspection PyTypeChecker
        completion = await client.chat.completions.create(**create_kwargs)
        return (completion.choices[0].message.content or "").strip()

    async def get_reply(
        self,
        prompt: str,
        query: str,
        context: Optional[list[dict[str, str]]] = None,
        client: "AsyncOpenAI" = None,
        model: str = None,
    ) -> str:
        model = model or self.default_model
        client = client or self.client
        messages = [
            {
                "role": "system",
                "content": prompt,
            }
        ]
        for item in context or []:
            role = item.get("role")
            content = str(item.get("content") or "").strip()
            if role in {"user", "assistant"} and content:
                messages.append({"role": role, "content": content})
        messages.append({"role": "user", "content": f"{query}"})
        # noinspection PyTypeChecker
        completion = await client.chat.completions.create(
            messages=messages,
            model=model,
            stream=False,
        )
        message = completion.choices[0].message
        return message.content
