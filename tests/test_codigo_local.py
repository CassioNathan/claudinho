"""O modelo local de código (codigo_local.py): o que ele lê, quando recusa e o que devolve. O Ollama é de mentira."""
import json

import codigo_local
import motores
import projetos


def liberar(monkeypatch, tmp_path):
    """Só a pasta do teste está liberada no painel."""
    monkeypatch.setattr(projetos, "pastas_liberadas", lambda: [tmp_path])


def ollama_pronto(monkeypatch, livre=64):
    monkeypatch.setattr(motores, "ollama_status", lambda: {"rodando": True, "modelos": [codigo_local.MODELO]})
    monkeypatch.setattr(motores, "tela_cheia", lambda: False)
    monkeypatch.setattr(codigo_local, "ram_livre_gb", lambda: livre)
    monkeypatch.setattr(codigo_local, "precisa_gb", lambda nome: 16.0)
    monkeypatch.setattr(codigo_local, "carregado", lambda nome: False)


def test_le_so_de_dentro_das_pastas_liberadas_e_nunca_segredo(monkeypatch, tmp_path):
    liberar(monkeypatch, tmp_path)
    (tmp_path / "a.py").write_text("def a():\n    return 1\n", encoding="utf-8")
    (tmp_path / ".env").write_text("SENHA=123", encoding="utf-8")
    fora = tmp_path.parent / "fora_codigo_local.py"
    fora.write_text("x = 1", encoding="utf-8")
    try:
        lidos, avisos = codigo_local.ler_arquivos(["a.py", ".env", str(fora), "nao_existe.py"], str(tmp_path))
    finally:
        fora.unlink()
    assert [nome for nome, _ in lidos] == ["a.py"]
    texto = " ".join(avisos)
    assert ".env: parece segredo" in texto and "fora das pastas liberadas" in texto and "nao_existe.py: não achei" in texto


def test_arquivo_grande_e_cortado_e_o_total_respeita_o_contexto(monkeypatch, tmp_path):
    liberar(monkeypatch, tmp_path)
    for i in range(4):
        (tmp_path / f"g{i}.py").write_text("x = 1\n" * 10_000, encoding="utf-8")   # 60 mil caracteres cada
    lidos, avisos = codigo_local.ler_arquivos([f"g{i}.py" for i in range(4)], str(tmp_path))
    assert all(len(texto) <= codigo_local.MAX_ARQUIVO for _, texto in lidos)
    assert sum(len(texto) for _, texto in lidos) <= codigo_local.MAX_ENTRADA
    assert any("grande demais" in a for a in avisos) and any("não coube" in a for a in avisos)


def test_recusa_sem_ollama_sem_modelo_com_jogo_e_com_pouca_memoria(monkeypatch):
    monkeypatch.setattr(motores, "ollama_status", lambda: {"rodando": False, "modelos": []})
    assert "Ollama não está aberto" in codigo_local.bloqueio()
    monkeypatch.setattr(motores, "ollama_status", lambda: {"rodando": True, "modelos": ["qwen3:1.7b"]})
    assert "falta baixar" in codigo_local.bloqueio()
    ollama_pronto(monkeypatch)
    monkeypatch.setattr(motores, "tela_cheia", lambda: True)
    assert "tela cheia" in codigo_local.bloqueio()
    ollama_pronto(monkeypatch, livre=6)
    assert "memória livre" in codigo_local.bloqueio()
    ollama_pronto(monkeypatch)
    assert codigo_local.bloqueio() is None


def test_modelo_ja_carregado_nao_e_barrado_pela_ram_que_ele_mesmo_ocupa(monkeypatch):
    ollama_pronto(monkeypatch, livre=0.1)
    assert "memória livre" in codigo_local.bloqueio()
    monkeypatch.setattr(codigo_local, "carregado", lambda nome: True)
    assert codigo_local.bloqueio() is None


def test_carregado_le_os_modelos_na_memoria_do_ollama(monkeypatch):
    monkeypatch.setattr(motores, "_ollama", lambda *a, **k: {"models": [{"name": codigo_local.MODELO}]})
    assert codigo_local.carregado(codigo_local.MODELO) and not codigo_local.carregado("outro:1b")
    monkeypatch.setattr(motores, "_ollama", lambda *a, **k: (_ for _ in ()).throw(OSError("fechado")))
    assert not codigo_local.carregado(codigo_local.MODELO)


def test_ram_que_o_modelo_pede_desconta_o_que_cabe_na_placa(monkeypatch):
    monkeypatch.setattr(motores, "_ollama", lambda *a, **k: {"models": [{"name": "m:1", "size": 18 * 1024 ** 3}]})
    monkeypatch.setattr(motores, "_vram_livre_mb", lambda: 5 * 1024)
    assert codigo_local.precisa_gb("m:1") == 18 - 5 + codigo_local.MARGEM_RAM_GB          # 5 GB da placa abatem
    monkeypatch.setattr(motores, "_vram_livre_mb", lambda: None)                           # sem placa: tudo na RAM
    assert codigo_local.precisa_gb("m:1") == 18 + codigo_local.MARGEM_RAM_GB
    monkeypatch.setattr(motores, "_vram_livre_mb", lambda: 40 * 1024)                      # placa enorme: piso de 8 GB
    assert codigo_local.precisa_gb("m:1") == 8.0


def test_escrever_manda_tarefa_e_arquivos_e_devolve_o_codigo_sem_segredo(monkeypatch, tmp_path):
    liberar(monkeypatch, tmp_path)
    ollama_pronto(monkeypatch)
    (tmp_path / "base.py").write_text("def soma(a, b):\n    return a + b\n", encoding="utf-8")
    enviado = {}

    def falso(caminho, corpo=None, timeout=120):
        enviado.update(caminho=caminho, corpo=corpo, timeout=timeout)
        chave = "sk-ant-api03-" + "A" * 40   # (em pedaços, como no teste de segredos: o detector do CI pega chave inteira)
        return {"message": {"content": f"### teste.py\n```python\nKEY = '{chave}'\n```"}, "eval_count": 42,
                "done_reason": "stop"}
    monkeypatch.setattr(motores, "_ollama", falso)
    saida = codigo_local.escrever("escreva testes pra soma", ["base.py"], str(tmp_path))
    usuario = enviado["corpo"]["messages"][1]["content"]
    assert enviado["caminho"] == "/api/chat" and enviado["corpo"]["model"] == codigo_local.MODELO
    assert "escreva testes pra soma" in usuario and "def soma(a, b)" in usuario
    assert enviado["corpo"]["options"]["num_ctx"] == codigo_local.CONTEXTO
    assert "### teste.py" in saida and "42 tokens" in saida and "confira antes de aplicar" in saida
    assert "A" * 40 not in saida                                    # a chave que o modelo escreveu não volta pro Claude
    registro = (codigo_local.sistema.DADOS / "codigo_local.jsonl").read_text(encoding="utf-8").splitlines()[-1]
    assert json.loads(registro)["arquivos"] == ["base.py"]


def test_saida_cortada_e_ollama_que_cai_viram_aviso(monkeypatch):
    ollama_pronto(monkeypatch)
    monkeypatch.setattr(motores, "_ollama", lambda *a, **k: {"message": {"content": "x = 1"}, "done_reason": "length"})
    assert "CORTADO" in codigo_local.escrever("faça algo")

    def cai(*a, **k):
        raise OSError("conexão recusada")
    monkeypatch.setattr(motores, "_ollama", cai)
    assert "o modelo local falhou" in codigo_local.escrever("faça algo")


def test_um_pedido_por_vez(monkeypatch):
    ollama_pronto(monkeypatch)
    assert codigo_local._TRAVA.acquire(blocking=False)
    try:
        assert "já está escrevendo" in codigo_local.escrever("outro pedido")
    finally:
        codigo_local._TRAVA.release()
