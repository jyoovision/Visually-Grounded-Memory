"""멀티모달 LLM. 다른 제공자로 바꾸려면 MultimodalLLM을 구현하고 get_llm을 고친다.

답의 형식은 프롬프트의 글이 아니라 pydantic 스키마로 정한다. 스키마는 서버에 응답 형식으로
넘기고(structured outputs), 받은 답도 같은 스키마로 검증한다.
"""

from __future__ import annotations

import base64
import types
from pathlib import Path
from typing import Protocol, Sequence, TypeVar, Union, get_args, get_origin

from openai import OpenAI, OpenAIError
from pydantic import BaseModel, ValidationError

from vgm.config import Settings

# (라벨, 이미지 경로). 라벨은 이미지 바로 앞에 텍스트로 들어가 모델이 이미지를 지칭할 수 있게 한다.
# 라벨이 빈 문자열이면 이미지만 보낸다.
LabeledImage = tuple[str, Path]

Answer = TypeVar("Answer", bound=BaseModel)


class MultimodalLLM(Protocol):
    def generate(
        self,
        system: str,
        user: str,
        schema: type[Answer],
        images: Sequence[LabeledImage] = (),
    ) -> Answer: ...


OPENAI_DEFAULT_URL = "https://api.openai.com/v1"


def openai_client(api_key: str | None, base_url: str | None) -> OpenAI:
    """OpenAI 클라이언트. 주소가 없으면 OpenAI 기본 주소를 직접 준다.
    base_url=None이면 클라이언트가 환경변수 OPENAI_BASE_URL을 읽는데, 그 값이 빈 문자열이면
    (비워 둔 셸 설정, 등록하지 않은 CI 비밀 값) 빈 주소로 접속하다 "Connection error"가 난다."""
    return OpenAI(api_key=api_key, base_url=base_url or OPENAI_DEFAULT_URL)


class OpenAICompatibleLLM:
    """OpenAI Chat Completions 형식을 따르고 structured outputs를 지원하는 서버에서 동작한다."""

    def __init__(self, api_key: str, base_url: str | None, model: str) -> None:
        self._client = openai_client(api_key, base_url)
        self._model = model

    def generate(
        self,
        system: str,
        user: str,
        schema: type[Answer],
        images: Sequence[LabeledImage] = (),
    ) -> Answer:
        # 스키마에 적은 항목 설명만으로는 모델이 따르지 않는 경우가 있어, 같은 설명을 글로도 붙인다.
        guide = f"{user}\n\n답의 각 항목에 적을 내용\n{describe(schema)}"
        content: list[dict] = [{"type": "text", "text": guide}]
        for label, path in images:
            encoded = base64.b64encode(path.read_bytes()).decode("ascii")
            if label:  # 라벨이 빈 이미지는 글 없이 이미지만 보낸다
                content.append({"type": "text", "text": label})
            content.append(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/jpeg;base64,{encoded}"},
                }
            )

        problem: object = "답이 비어 있습니다"
        for _ in range(2):  # 형식에 맞지 않는 답이 오면 한 번만 다시 부른다
            try:
                response = self._client.chat.completions.parse(
                    model=self._model,
                    messages=[
                        {"role": "system", "content": system},
                        {"role": "user", "content": content},
                    ],
                    response_format=schema,
                )
            except ValidationError as error:
                problem = error
                continue
            except OpenAIError as error:
                raise RuntimeError(f"LLM 호출에 실패했습니다: {error}") from error
            answer = response.choices[0].message.parsed
            if answer is not None:
                return answer
        raise RuntimeError(
            f"LLM 응답이 {schema.__name__} 형식에 맞지 않습니다: {problem}"
        )


def describe(schema: type[BaseModel], indent: str = "") -> str:
    """스키마의 항목 이름과 설명을 한 줄씩 적는다. 안에 든 모델의 항목은 들여 쓴다."""
    lines = []
    for name, field in schema.model_fields.items():
        lines.append(f"{indent}- {name}: {field.description or ''}".rstrip())
        inner = _model_in(field.annotation)
        if inner is not None:
            lines.append(describe(inner, indent + "  "))
    return "\n".join(lines)


def _model_in(annotation: object) -> type[BaseModel] | None:
    """list[X]나 X | None 안에 든 모델 X. 없으면 None."""
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return annotation
    if get_origin(annotation) in (list, Union, types.UnionType):
        for inner in get_args(annotation):
            found = _model_in(inner)
            if found is not None:
                return found
    return None


def get_llm(settings: Settings, model: str | None = None) -> MultimodalLLM:
    """설정에 적힌 모델로 연결한다. model을 주면 같은 서버의 그 모델을 쓴다."""
    model = model or settings.llm_model
    if not settings.llm_api_key or not model:
        raise RuntimeError(
            "LLM 설정이 없습니다. .env에 OPENAI_API_KEY와 VGM_LLM_MODEL을 채워 주세요 "
            "(.env.example 참고)."
        )
    return OpenAICompatibleLLM(settings.llm_api_key, settings.llm_base_url, model)
