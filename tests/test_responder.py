"""A regra do tempo de responder um chat pelo balão (pouco tempo pra começar, depois tempo pra escrever devagar)."""
import responder


def pedido(criado=0.0, **kw):
    p = responder.novo({"session_id": "s1", "projeto": "lc-pedir"})
    p.update(criado=criado, **kw)
    return p


def test_prazo_muda_conforme_voce_age():
    p = pedido()
    assert responder.prazo(p) == responder.APARECER_S            # balão ainda nem apareceu
    p["mostrado"] = 10
    assert responder.prazo(p) == 10 + responder.COMECAR_S        # apareceu: pouco tempo pra começar
    p["comecou"] = 35
    assert responder.prazo(p) == 35 + responder.ESCREVER_S       # começou: dá pra digitar devagar
    p["comecou"] = 700
    assert responder.prazo(p) == responder.TOTAL_S               # mas nunca passa do total


def test_esperar_desiste_quando_o_prazo_passa():
    p = pedido(mostrado=1)
    tempos = iter([5, 20, responder.COMECAR_S + 2])
    responder.esperar(p, relogio=lambda: next(tempos), passo=0)
    assert p["evento"].is_set() and p["texto"] is None


def test_entregar_e_desistir():
    p = pedido()
    responder.entregar(p, "roda os testes")
    responder.desistir(p)                                       # depois de entregue, não apaga
    assert p["texto"] == "roda os testes" and not responder.pendente(p)
    q = pedido()
    responder.desistir(q)
    responder.entregar(q, "tarde demais")
    assert q["texto"] is None


def test_sem_comecar_nao_segura_o_chat_muito_tempo():
    """Segurar o fim do chat deixa ele "trabalhando" no app: o mouse em cima recomeça o tempo, mas tem teto."""
    p = pedido(mostrado=40)
    assert responder.prazo(p) == responder.SEM_COMECAR_S
    p["comecou"] = 41                                           # começou a responder: aí espera você escrever
    assert responder.prazo(p) == 41 + responder.ESCREVER_S


def test_esperando_a_vez_nao_vence_antes_do_teto_e_recomeca_ao_aparecer():
    """Outro chat terminou junto (ou a revisão empurrou o aviso de volta): o tempo pra aparecer vira o teto."""
    p = pedido()
    responder.na_fila(p)
    assert responder.prazo(p) == responder.SEM_COMECAR_S         # e não os APARECER_S
    p["mostrado"] = 30
    responder.na_fila(p)                                        # empurrado de volta: o tempo de começar recomeça depois
    assert "mostrado" not in p and responder.prazo(p) == responder.SEM_COMECAR_S
    responder.mostrado(p)
    assert responder.prazo(p) <= responder.SEM_COMECAR_S         # (o teto continua valendo)
    q = pedido(comecou=5)
    responder.na_fila(q)                                        # já começou a responder: não mexe
    assert not q.get("na_fila")
