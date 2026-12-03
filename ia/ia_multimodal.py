"""
ARboIA — Integração opcional com IA multimodal

Suporta:
  - OpenAI padrão (sk-...);
  - provedores compatíveis com a API OpenAI via OPENAI_BASE_URL;
  - Coarena (coa_...), detectada automaticamente em https://coarena.ai/api/v1.

Lê a chave de OPENAI_API_KEY (ou ARBOIA_API_KEY / COARENA_API_KEY) do
ambiente/.env. Se a chave não existir ou a chamada falhar, retorna `None`
e o sistema usa o modo local (OCR + regras) automaticamente.

NUNCA coloque a chave diretamente neste arquivo.
"""

from __future__ import annotations

import base64
import json
import mimetypes
import os
import re
from typing import Any

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:  # pragma: no cover
    pass


MODELO_PADRAO = "gpt-4o-mini"
BASE_COARENA = "https://coarena.ai/api/v1"
MODELOS_COARENA_PREFERIDOS = [
    "gemini-3-8-flash",
    "gpt-6-2-astra",
    "gemini-4-argon",
    "gpt-6-luna",
]

PROMPT_SISTEMA = """Você é o ARboIA, um assistente pedagógico brasileiro que apoia
estudantes do ensino médio em um jogo sobre os limites planetários.

Sua função é ler a foto das fichas dispostas na mesa, AVALIAR a proposta com
uma nota de 0 a 100 e devolver um feedback que estimule a reflexão. Você NÃO
dá "a resposta certa": reconhece o que foi bem feito, aponta o que falta e
incentiva o jogador a conseguir uma nota maior que a mínima da fase.

As fichas são de três tipos:
- AZUL: limite planetário (clima, biodiversidade funcional, extinção biótica,
  ciclo do nitrogênio, ciclo do fósforo, uso do solo, água doce, acidificação
  dos oceanos, aerossóis atmosféricos, novas entidades químicas, camada de ozônio)
- LARANJA: problemática socioambiental
- VERDE: intervenção proposta

Responda EXATAMENTE em JSON válido, sem markdown e sem texto fora do JSON:
{
  "sucesso": true,
  "modo": "multimodal",
  "nota": 85,
  "justificativa_nota": "Por que essa nota faz sentido para a montagem.",
  "pontos_fortes": ["Coisas bem feitas na combinação."],
  "pontos_fracos": ["O que falta ou pode melhorar."],
  "incentivo": "Frase curta incentivando o jogador a melhorar a nota.",
  "limites": [
    {"id": "clima", "codigo": "L1", "nome": "Mudança climática",
     "pontuacao": 0.9, "central": true}
  ],
  "problematicas": [
    {"codigo": "P1.1", "texto": "texto lido ou parafraseado",
     "limite_id": "clima", "pontuacao": 0.8}
  ],
  "intervencoes": [
    {"codigo": "I1.1", "texto": "texto lido ou parafraseado",
     "limite_id": "clima", "afeta": ["clima", "fosforo"], "pontuacao": 0.8}
  ],
  "sinergias": [{"texto": "Uma ação ajuda dois limites ao mesmo tempo.", "forca": 2}],
  "tradeoffs": [{"texto": "Efeito colateral identificado.", "forca": 2}],
  "observacoes": "Breve descrição do que você viu na imagem."
}

IDs possíveis: clima, biodiversidade, extincao, nitrogenio, fosforo,
uso_solo, agua, oceanos, aerossois, entidades_quimicas, ozonio.

Como calcular a nota (inteiro de 0 a 100): 10 por tipo de ficha presente
(limite, problemática, intervenção); +10 se os três tipos estiverem juntos;
até 30 por conexão entre limites (10 por limite, máximo 3); até 20 por
sinergias (10 cada, máximo 2); até 10 por efeitos colaterais (5 cada, máximo 2);
+10 se houver limite central (clima ou biodiversidade). Você pode ajustar até
5 pontos para cima quando a justificativa dos estudantes for coerente.

Seja sempre encorajador: mesmo uma proposta simples deve receber um incentivo
concreto para melhorar. Nunca use linguagem punitiva.

Se não conseguir ler nada, responda: {"sucesso": false, "modo": "multimodal",
"observacoes": "motivo"}.
"""


# --------------------------------------------------------------------------- #
# Configuração
# --------------------------------------------------------------------------- #

def obter_configuracao(chave_override: str | None = None,
                       base_override: str | None = None,
                       modelo_override: str | None = None) -> tuple[str | None, str | None, str]:
    """
    Retorna (chave, base_url, modelo).

    A configuração salva no navegador (override) tem prioridade sobre o .env,
    permitindo usar qualquer API compatível com o formato OpenAI sem editar arquivos.
    """
    chave = (
        (chave_override or "").strip()
        or (os.getenv("OPENAI_API_KEY") or "").strip()
        or (os.getenv("ARBOIA_API_KEY") or "").strip()
        or (os.getenv("COARENA_API_KEY") or "").strip()
    )

    if not chave or chave.upper().startswith("SK-PROJ-COLOQUE") or chave.upper().startswith("COA_COLOQUE") or "COLOQUE_SUA" in chave.upper():
        return None, None, MODELO_PADRAO

    base = (
        (base_override or "").strip()
        or (os.getenv("OPENAI_BASE_URL") or "").strip()
        or (os.getenv("ARBOIA_BASE_URL") or "").strip()
        or (BASE_COARENA if chave.startswith("coa_") else None)
    )
    modelo = (
        (modelo_override or "").strip()
        or (os.getenv("OPENAI_MODEL") or "").strip()
        or (MODELOS_COARENA_PREFERIDOS[0] if chave.startswith("coa_") else MODELO_PADRAO)
    )
    return chave, base or None, modelo


def chave_disponivel(chave: str | None = None) -> bool:
    """Verifica se há chave configurada e se a biblioteca está instalada."""
    if not (chave or "").strip() and not obter_configuracao()[0]:
        return False
    try:
        import openai  # noqa: F401
    except ImportError:
        return False
    return True


def status_configuracao(chave: str | None = None, base: str | None = None,
                        modelo: str | None = None) -> dict[str, Any]:
    """Resumo da configuração da API para a tela de Configurações."""
    chave_cfg, base_cfg, modelo_cfg = obter_configuracao(chave, base, modelo)
    try:
        import openai  # noqa: F401
        biblioteca = True
    except ImportError:
        biblioteca = False

    mascarada = "—"
    if chave_cfg and len(chave_cfg) > 9:
        mascarada = f"{chave_cfg[:5]}…{chave_cfg[-4:]}"
    return {
        "configurada": bool(chave_cfg and biblioteca),
        "biblioteca": biblioteca,
        "origem": "neste navegador" if (chave or "").strip() else ".env / ambiente",
        "modelo": modelo_cfg,
        "base": base_cfg or "OpenAI oficial",
        "chave_mascarada": mascarada,
    }


def testar_conexao(chave: str | None = None, base: str | None = None,
                   modelo: str | None = None) -> tuple[bool, str]:
    """Faz uma chamada mínima (sem imagem) para validar chave/base/modelo."""
    if not chave_disponivel(chave):
        return False, "Chave de API não configurada ou biblioteca 'openai' ausente."
    from openai import OpenAI

    chave_cfg, base_cfg, modelo_cfg = obter_configuracao(chave, base, modelo)
    try:
        cliente = (OpenAI(base_url=base_cfg, api_key=chave_cfg) if base_cfg
                   else OpenAI(api_key=chave_cfg))
        resposta = cliente.chat.completions.create(
            model=modelo_cfg,
            messages=[{"role": "user", "content": "Responda apenas: OK"}],
            max_tokens=5,
            timeout=30,
        )
        return True, f"Conexão OK com {modelo_cfg}."
    except Exception as exc:  # noqa: BLE001
        return False, f"{type(exc).__name__}: {str(exc)[:220]}"


# --------------------------------------------------------------------------- #
# Imagem e parsing
# --------------------------------------------------------------------------- #

def _codificar_imagem(caminho: str) -> tuple[str, str]:
    """Codifica imagem em base64 e infere o MIME."""
    with open(caminho, "rb") as arquivo:
        dados = arquivo.read()
    mime, _ = mimetypes.guess_type(caminho)
    if not mime or not mime.startswith("image/"):
        mime = "image/jpeg"
    return base64.b64encode(dados).decode("utf-8"), mime


def _extrair_json(conteudo: str) -> dict[str, Any] | None:
    """Extrai JSON de uma resposta que pode vir com markdown ou texto ao redor."""
    conteudo = conteudo.strip()

    bloco = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", conteudo, re.DOTALL)
    candidatos = [bloco.group(1)] if bloco else []

    inicio = conteudo.find("{")
    fim = conteudo.rfind("}")
    if inicio != -1 and fim > inicio:
        candidatos.append(conteudo[inicio:fim + 1])

    for candidato in candidatos:
        try:
            dados = json.loads(candidato)
            if isinstance(dados, dict):
                return dados
        except json.JSONDecodeError:
            continue
    return None


# --------------------------------------------------------------------------- #
# API principal
# --------------------------------------------------------------------------- #

def analisar_imagem(caminho: str, modelo: str | None = None,
                    chave: str | None = None, base: str | None = None) -> dict[str, Any] | None:
    """
    Tenta analisar a imagem com um modelo multimodal.

    Aceita chave/base/modelo vindos da configuração do navegador; se ausentes,
    usa o .env. Retorna `None` se não houver chave, biblioteca ou a chamada falhar.
    """
    if not chave_disponivel(chave):
        return None

    from openai import OpenAI

    chave_cfg, base_cfg, modelo_cfg = obter_configuracao(chave, base, modelo)
    base = base if base is not None else base_cfg
    modelo = modelo or modelo_cfg
    modelos_tentados: list[str] = []
    for tentativa in range(2):
        try:
            # Inicialização do cliente e leitura/codificação também dentro do try:
            # erros de configuração/arquivo devem cair no OCR local, não em 500.
            cliente = (OpenAI(base_url=base, api_key=chave_cfg) if base
                       else OpenAI(api_key=chave_cfg))
            imagem_base64, mime = _codificar_imagem(caminho)
            resposta = cliente.chat.completions.create(
                model=modelo,
                messages=[
                    {"role": "system", "content": PROMPT_SISTEMA},
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "text",
                                "text": (
                                    "Analise esta foto das fichas montadas pelos "
                                    "estudantes e devolva o JSON pedido."
                                ),
                            },
                            {
                                "type": "image_url",
                                "image_url": {
                                    "url": f"data:{mime};base64,{imagem_base64}",
                                    "detail": "high",
                                },
                            },
                        ],
                    },
                ],
                temperature=0.2,
                max_tokens=2500,
                timeout=90,
            )
            conteudo = resposta.choices[0].message.content or ""
            dados = _extrair_json(conteudo)
            if dados is None:
                print("[ARborIA] Modelo não devolveu JSON válido; usando modo local.")
                return None

            # A Coarena pede que as respostas sejam avaliadas; registramos um
            # "up" quando a análise deu certo. Falha aqui nunca quebra o jogo.
            if base and "coarena.ai" in base:
                try:
                    cliente.post(
                        "/feedback",
                        body={"request_id": resposta.id, "rating": "up"},
                        cast_to=object,
                    )
                except Exception:  # noqa: BLE001 - feedback é opcional
                    pass

            dados.setdefault("sucesso", True)
            dados.setdefault("modo", "multimodal")
            return dados

        except Exception as exc:  # noqa: BLE001 - fallback é intencional
            nome = type(exc).__name__
            modelos_tentados.append(modelo)
            mensagem = str(exc)

            # Modelo inválido no provedor: tenta um preferido uma única vez.
            if (tentativa == 0 and base == BASE_COARENA
                    and ("model" in mensagem.lower() or "not found" in mensagem.lower())):
                modelo = MODELOS_COARENA_PREFERIDOS[0]
                print(f"[ARborIA] Modelo alternado para {modelo} ({nome}).")
                continue

            # Log sem expor a chave de API. Render captura stdout/stderr.
            print(f"[ARborIA] IA multimodal falhou ({nome}); modelo={modelo}; base={base or 'OpenAI padrão'}; detalhe={mensagem[:300]}")
            return None

    return None


if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2:
        print("Uso: python ia/ia_multimodal.py caminho/da/imagem.jpg")
        raise SystemExit(1)
    resultado = analisar_imagem(sys.argv[1])
    print(json.dumps(resultado, ensure_ascii=False, indent=2)
          if resultado else "Sem resultado multimodal — usar modo local.")
