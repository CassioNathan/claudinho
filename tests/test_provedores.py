"""GPT (OpenAI) e Gemini (Google) como motor: escolha do modelo, o pedido, o chat com ferramentas e o fluxo.
Nada sai pra rede: o _http (ou o urlopen) é trocado por um falso."""
import io
import json
import urllib.error

import pytest

import motores

HTTP_DE_VERDADE = motores._http   # (o urlopen é que vira falso)


@pytest.fixture(autouse=True)
def limpo(monkeypatch):
    monkeypatch.setattr(motores, "_LISTAS", {})
    monkeypatch.setitem(motores.CONFIG, "escolhidos", {})
    monkeypatch.setattr(motores, "chave_de", lambda p: "chave-de-teste")
    monkeypatch.setattr(motores.consumo, "registrar", lambda *a, **k: None)


def test_escolhe_o_mais_novo_de_cada_nivel_e_respeita_o_painel():
    motores._LISTAS["openai"] = {"ids": ["gpt-4.1-mini", "gpt-5-mini", "gpt-5.4-mini", "gpt-5.4-nano", "gpt-5.4",
                                        "gpt-5", "gpt-5-mini-2025-08-07", "gpt-4o"], "erro": None}
    assert motores.modelo_do_nivel("openai", "haiku") == "gpt-5.4-nano"
    assert motores.modelo_do_nivel("openai", "sonnet") == "gpt-5.4-mini"
    assert motores.modelo_do_nivel("openai", "opus") == "gpt-5.4"
    motores.CONFIG["escolhidos"] = {"openai": {"opus": "gpt-5"}}
    assert motores.modelo_do_nivel("openai", "opus") == "gpt-5"
    # Gemini: sem lista (sem internet), a reserva; o Esperto fica no Flash (o Pro não é do plano grátis)
    assert motores.modelo_do_nivel("gemini", "sonnet") == "gemini-flash-latest"
    motores._LISTAS["gemini"] = {"ids": ["gemini-3.1-flash-lite", "gemini-3.5-flash-lite", "gemini-3.6-flash",
                                        "gemini-3.8-flash", "gemini-3.1-pro", "gemini-3-flash-preview"], "erro": None}
    assert motores.modelo_do_nivel("gemini", "haiku") == "gemini-3.5-flash-lite"
    assert motores.modelo_do_nivel("gemini", "opus") == "gemini-3.8-flash"


def test_escolhidos_validos_so_guarda_o_que_existe():
    assert motores.escolhidos_validos({"gemini": {"opus": " gemini-3.1-pro ", "xx": "a", "haiku": ""},
                                       "outro": {"opus": "b"}, "openai": "lixo"}) == {"gemini": {"opus": "gemini-3.1-pro"}}


def test_listar_modelos_tira_o_prefixo_e_avisa_chave_recusada(monkeypatch):
    monkeypatch.setattr(motores, "_http", lambda *a, **k: {"data": [{"id": "models/gemini-3.8-flash"}, {"id": "gemma-4"}]})
    assert motores.listar_modelos("gemini") == ["gemini-3.8-flash", "gemma-4"]

    def recusa(*a, **k):
        raise urllib.error.HTTPError("u", 401, "no", {}, io.BytesIO(b'{"error": {"message": "bad key"}}'))
    monkeypatch.setattr(motores, "_http", HTTP_DE_VERDADE)
    monkeypatch.setattr(motores.urllib.request, "urlopen", recusa)
    motores.listar_modelos("openai")
    assert "recusada" in motores._LISTAS["openai"]["erro"]
    monkeypatch.setitem(motores.CONFIG, "motor", "openai")
    assert motores.disponivel() == (False, motores._LISTAS["openai"]["erro"])
    monkeypatch.setattr(motores, "chave_de", lambda p: "")
    assert motores.disponivel() == (False, "falta a chave do GPT")


def test_completar_manda_imagem_e_o_limite_certo(monkeypatch):
    pedidos = []

    def http(provedor, caminho, corpo=None, timeout=120, fluxo=False):
        pedidos.append((provedor, caminho, corpo))
        return {"choices": [{"message": {"content": " Piada pronta. "}}], "usage": {"prompt_tokens": 5}}
    monkeypatch.setattr(motores, "_http", http)
    monkeypatch.setitem(motores.CONFIG, "motor", "gemini")
    monkeypatch.setitem(motores.CONFIG, "modelos", dict(motores.TAREFAS_PADRAO, piadas="haiku"))
    img = {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": "QUJD"}}
    assert motores.completar("conta uma", imagens=[img], tarefa="piadas", max_tokens=100) == "Piada pronta."
    _, caminho, corpo = pedidos[0]
    assert caminho == "/chat/completions" and corpo["model"] == "gemini-flash-lite-latest"
    assert corpo["max_tokens"] > 100 and "max_completion_tokens" not in corpo
    assert corpo["messages"][0]["content"][1] == {"type": "image_url",
                                                  "image_url": {"url": "data:image/jpeg;base64,QUJD"}}
    monkeypatch.setitem(motores.CONFIG, "motor", "openai")
    motores.completar("oi", tarefa="piadas", max_tokens=100)
    assert "max_completion_tokens" in pedidos[1][2]


def test_limite_estourado_cai_pro_local(monkeypatch):
    def http(*a, **k):
        raise motores.LimiteEstourado("o limite do Gemini estourou")
    monkeypatch.setattr(motores, "_http", http)
    monkeypatch.setitem(motores.CONFIG, "motor", "gemini")
    monkeypatch.setattr(motores, "local_pode", lambda imagens=(): True)
    monkeypatch.setattr(motores, "_completar_ollama", lambda *a, **k: "do local")
    assert motores.completar("oi", tarefa="piadas") == "do local"
    monkeypatch.setattr(motores, "local_pode", lambda imagens=(): False)
    with pytest.raises(motores.LimiteEstourado):
        motores.completar("oi", tarefa="piadas")


def test_modelo_que_nao_aceita_reasoning_tenta_de_novo_sem(monkeypatch):
    corpos = []

    def http(provedor, caminho, corpo=None, timeout=120, fluxo=False):
        corpos.append(corpo)
        if "reasoning_effort" in corpo:
            raise RuntimeError("o GPT respondeu 400: Unsupported parameter: 'reasoning_effort'")
        return {"choices": [{"message": {"content": "ok"}}]}
    monkeypatch.setattr(motores, "_http", http)
    assert motores._pedir("openai", motores._corpo("openai", "gpt-x", [], 10))[0] == "ok"
    assert len(corpos) == 2


def test_chat_usa_ferramenta_e_o_print_vai_como_imagem(monkeypatch):
    respostas = iter([
        {"choices": [{"message": {"content": None, "tool_calls": [
            {"id": "c1", "type": "function", "function": {"name": "musica", "arguments": '{"argumentos": ["pausar"]}'}},
            {"id": "c2", "type": "function", "function": {"name": "ver_tela", "arguments": "{}"}}]}}]},
        {"choices": [{"message": {"content": "Pausei e vi a tela."}}]},
    ])
    enviados = []

    def http(provedor, caminho, corpo=None, timeout=120, fluxo=False):
        enviados.append(json.loads(json.dumps(corpo)))
        return next(respostas)
    monkeypatch.setattr(motores, "_http", http)
    monkeypatch.setattr(motores, "rodar_ajudante", lambda nome, args: f"{nome} {args[0]} feito")
    monkeypatch.setattr(motores, "ver_tela", lambda alvo: [
        {"type": "text", "text": "print (janela, 10x10)"},
        {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": "WFla"}}])
    usadas = []
    chat = motores.ChatProvedor("gemini", lambda: "seja o Claudinho", lambda nome, entrada: usadas.append(nome))
    assert chat.perguntar("pausa e olha a tela") == ("Pausei e vi a tela.", None, None)
    assert usadas == ["musica", "ver_tela"]
    conversa = enviados[1]["messages"]
    assert [m["role"] for m in conversa] == ["system", "user", "assistant", "tool", "tool", "user"]
    assert conversa[3]["content"] == "musica pausar feito"
    assert conversa[5]["content"][1]["image_url"]["url"].endswith("WFla")
    params = enviados[0]["tools"][0]["function"]["parameters"]
    assert "additionalProperties" not in params   # (o Gemini recusa)
    assert chat.mensagens[-1] == {"role": "assistant", "content": "Pausei e vi a tela."}


class FluxoFalso(io.BytesIO):
    pass


def test_chat_em_fluxo_fala_frase_a_frase(monkeypatch):
    def linha(d):
        return b"data: " + json.dumps(d).encode() + b"\n"
    sse = (linha({"choices": [{"delta": {"content": "Oi, tudo certo por aqui. "}}]})
           + linha({"choices": [{"delta": {"content": "E com você"}}]})
           + linha({"choices": [{"delta": {"content": "?"}}], "usage": {"prompt_tokens": 3}}) + b"data: [DONE]\n")
    monkeypatch.setattr(motores, "_http", lambda *a, **k: FluxoFalso(sse))
    frases = []
    chat = motores.ChatProvedor("openai", lambda: "s", modelo="auto")
    resposta, _, erro = chat.perguntar("oi", ao_frase=frases.append)
    assert erro is None and resposta == "Oi, tudo certo por aqui. E com você?"
    assert frases == ["Oi, tudo certo por aqui.", "E com você?"]


def test_fluxo_junta_a_chamada_de_ferramenta_em_pedacos(monkeypatch):
    def linha(d):
        return b"data: " + json.dumps(d).encode() + b"\n"
    sse = (linha({"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "c1", "function": {"name": "abrir",
                                                                                           "arguments": '{"argu'}}]}}]})
           + linha({"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": 'mentos": ["site"]}'}}]}}]})
           + b"data: [DONE]\n")
    monkeypatch.setattr(motores, "_http", lambda *a, **k: FluxoFalso(sse))
    texto, chamadas, _ = motores._rodada("openai", {"stream": True}, 10, lambda t: None, lambda: False)
    assert texto == "" and chamadas[0]["function"] == {"name": "abrir", "arguments": '{"argumentos": ["site"]}'}
