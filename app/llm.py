"""Model adapter. The support agent only needs `answer`, so tests run offline.

OfflineModel is deterministic and used for tests and the local demo.
BedrockModel calls Amazon Bedrock through the Converse API when SCALE_MODEL_PROVIDER=bedrock.
"""

from __future__ import annotations

from typing import Protocol

from app.config import Settings


class ChatModel(Protocol):
    name: str

    def answer(self, question: str, context: list[str]) -> str: ...


class OfflineModel:
    name = "offline-template-v1"

    def answer(self, question: str, context: list[str]) -> str:
        if not context:
            return "I could not find this in our help articles, so I am passing it to the support team."
        return f"Based on our help article: {context[0]}"


class BedrockModel:
    """Answers with a Bedrock model. Needs AWS credentials; not used in tests."""

    name = "bedrock"

    def __init__(self, settings: Settings) -> None:
        import boto3

        self._client = boto3.client("bedrock-runtime", region_name=settings.aws_region)
        self._model_id = settings.bedrock_model_id

    def answer(self, question: str, context: list[str]) -> str:
        prompt = "Answer using only these articles:\n" + "\n".join(context) + f"\n\nQuestion: {question}"
        resp = self._client.converse(
            modelId=self._model_id,
            messages=[{"role": "user", "content": [{"text": prompt}]}],
            inferenceConfig={"maxTokens": 200, "temperature": 0},
        )
        return resp["output"]["message"]["content"][0]["text"].strip()


def build_model(settings: Settings) -> ChatModel:
    return BedrockModel(settings) if settings.model_provider == "bedrock" else OfflineModel()
