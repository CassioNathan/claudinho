"""Responder um chat do Claude Code pelo balão do Claudinho (texto ou voz).

O gancho do chat (Stop: terminou; PermissionRequest do AskUserQuestion: pergunta com opções) fica esperando aqui
enquanto você decide. A regra do tempo:

- o balão ainda nem apareceu (fila, resumo sendo feito): até APARECER_S, depois desiste. Esperando a vez atrás de
  outro balão importante (outro chat que terminou, a revisão do Júnior): até o teto SEM_COMECAR_S (`na_fila`);
- apareceu: COMECAR_S pra você começar (clicar em "responder", escolher). O mouse em cima ("estou lendo") recomeça
  esse tempo, mas ele falando NÃO: a fala longa segurava o chat como "trabalhando" no app por minutos;
- sem começar, nunca mais que SEM_COMECAR_S no total: segurar o fim do chat deixa ele pendente no app;
- começou: ESCREVER_S pra terminar (dá pra digitar devagar ou falar no microfone).

Desistiu (o tempo acabou, fechou o campo, mandou mensagem pelo próprio app): o chat segue como se o Claudinho não
existisse (termina normal ou a pergunta aparece no app).
"""
import re
import threading
import time
from pathlib import Path

APARECER_S = 20
COMECAR_S = 20
SEM_COMECAR_S = 60   # o chat fica "trabalhando" no app enquanto eu seguro: sem você começar, solto logo
ESCREVER_S = 600
TOTAL_S = 840   # nunca mais que isso (o gancho do Claude Code tem 960 s)


def novo(dados, **extra):
    dados = dados if isinstance(dados, dict) else {}
    return dict({"sid": str(dados.get("session_id") or dados.get("pasta") or "?"),
                 "projeto": str(dados.get("projeto") or "?"), "pasta": str(dados.get("pasta") or ""),
                 "texto": None, "evento": threading.Event(), "criado": time.time()}, **extra)


def prazo(pedido):
    """Até quando o pedido espera, do jeito que ele está agora."""
    if pedido.get("comecou"):
        limite = pedido["comecou"] + ESCREVER_S
    elif pedido.get("mostrado"):
        limite = pedido["mostrado"] + COMECAR_S
    elif pedido.get("na_fila"):   # esperando a vez atrás de outro balão: o teto, que já é curto, é o limite
        limite = pedido["criado"] + SEM_COMECAR_S
    else:
        limite = pedido["criado"] + APARECER_S
    if not pedido.get("comecou"):
        limite = min(limite, pedido["criado"] + SEM_COMECAR_S)
    return min(limite, pedido["criado"] + TOTAL_S)


def esperar(pedido, relogio=time.time, passo=0.5):
    """Segura a thread do servidor até a resposta chegar ou o prazo acabar (o prazo muda enquanto espera)."""
    while not pedido["evento"].wait(passo):
        if relogio() > prazo(pedido):
            break
    pedido["evento"].set()


def entregar(pedido, texto):
    if not pedido["evento"].is_set():
        pedido["texto"] = texto
        pedido["evento"].set()


def desistir(pedido):
    if pedido and not pedido["evento"].is_set():
        pedido["texto"] = None
        pedido["evento"].set()


def pendente(pedido):
    return bool(pedido) and not pedido["evento"].is_set()


def comecou(pedido):
    if pedido is not None and not pedido.get("comecou"):
        pedido["comecou"] = time.time()


def na_fila(pedido):
    """O balão dele está esperando outro sair da tela (ou foi empurrado de volta pra fila): o tempo pra começar só
    conta quando ele aparecer de novo, dentro do teto SEM_COMECAR_S."""
    if pedido is not None and not pedido.get("comecou"):
        pedido["na_fila"] = True
        pedido.pop("mostrado", None)


def mostrado(pedido, de_novo=False):
    """O balão dele apareceu (`de_novo`: você está com o mouse em cima, lendo: o tempo pra começar recomeça)."""
    if pedido is not None and (de_novo or not pedido.get("mostrado")):
        pedido["mostrado"] = time.time()


def arquivo_recado(dados, sid):
    """O sinal de que tem recado seu pra esse chat: sem ele, o gancho PostToolUse sai sem chamar o Claudinho (roda em
    toda ferramenta de todo chat). O hook/claudinho_notificar.py tem a mesma conta (ele roda sem os módulos daqui)."""
    return Path(dados) / "recados" / (re.sub(r"[^\w-]", "_", str(sid or "?"))[:120] or "_")


def marcar_recado(dados, sid, tem):
    try:
        arq = arquivo_recado(dados, sid)
        if tem:
            arq.parent.mkdir(parents=True, exist_ok=True)
            arq.touch()
        else:
            arq.unlink(missing_ok=True)
    except OSError:
        pass
