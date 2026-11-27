"""Único ponto de contato com a IA. Para trocar de IA, só este arquivo muda."""
from __future__ import annotations

import json
from typing import Protocol


class LLMProvider(Protocol):
    def generate_json(self, system: str, prompt: str) -> dict: ...


class AIError(Exception):
    pass


class GeminiProvider:
    """Gemini pela API do Google (camada gratuita no teste).

    Atenção: o nome do modelo muda com o tempo. Ele vem da configuração
    (GEMINI_MODEL) para você poder trocar sem mexer no código.
    """

    def __init__(self, api_key: str, model: str = "gemini-2.5-flash"):
        if not api_key:
            raise AIError("Falta a chave GEMINI_API_KEY nos secrets.")
        from google import genai  # importado aqui para os testes não exigirem o pacote

        self._client = genai.Client(api_key=api_key)
        self._model = model

    def generate_json(self, system: str, prompt: str) -> dict:
        from google.genai import types

        last_error: Exception | None = None
        for _ in range(2):  # uma nova tentativa se o JSON vier quebrado
            try:
                resp = self._client.models.generate_content(
                    model=self._model,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=system,
                        response_mime_type="application/json",
                        temperature=0.1,
                    ),
                )
                return json.loads(resp.text)
            except json.JSONDecodeError as exc:
                last_error = exc
            except Exception as exc:  # limite da cota, rede, etc.
                raise AIError(f"Falha ao falar com a IA: {exc}") from exc
        raise AIError(f"A IA devolveu uma resposta inválida: {last_error}")


class FakeProvider:
    """IA falsa para testes: devolve respostas pré-definidas, em ordem."""

    def __init__(self, *responses: dict):
        self.responses = list(responses)
        self.calls: list[tuple[str, str]] = []

    def generate_json(self, system: str, prompt: str) -> dict:
        self.calls.append((system, prompt))
        if not self.responses:
            raise AIError("FakeProvider sem respostas.")
        return self.responses.pop(0)
