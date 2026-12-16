"""Tarefa feita pelo modelo local (tarefa_local.py): o contrato de testes, as rodadas e o que nunca pode acontecer.
O repositório git e o pytest são de verdade; só o modelo é de mentira."""
import subprocess
import sys

import pytest

import tarefa_local as tl

TESTE = "from soma import soma\n\n\ndef test_soma():\n    assert soma(2, 3) == 5\n"


def repo(tmp_path):
    pasta = tmp_path / "projeto"
    pasta.mkdir()
    for cmd in (["init", "-q"], ["config", "user.email", "t@t"], ["config", "user.name", "teste"]):
        subprocess.run(["git", "-C", str(pasta), *cmd], check=True)
    (pasta / "soma.py").write_text("def soma(a, b):\n    raise NotImplementedError\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(pasta), "add", "."], check=True)
    subprocess.run(["git", "-C", str(pasta), "commit", "-q", "-m", "inicio"], check=True)
    return pasta


def modelo(*respostas):
    """O modelo de mentira: devolve as respostas em ordem e guarda o que recebeu."""
    fila, recebidas = list(respostas), []

    def gerar(mensagens):
        recebidas.append(mensagens[-1]["content"])
        return fila.pop(0) if fila else ""
    return gerar, recebidas


def arquivo(caminho, corpo):
    return f"### {caminho}\n```python\n{corpo}```\n"


def git(pasta, *args):
    return subprocess.run(["git", "-C", str(pasta), *args], capture_output=True, text=True).stdout.strip()


def test_contrato_pela_metade_ou_fora_do_lugar_nao_comeca(tmp_path):
    pasta = repo(tmp_path)
    assert "não é um repositório" in tl.TarefaLocal("x", tmp_path).conferir()
    assert "metade" in tl.TarefaLocal("x", pasta, testes={"tests/test_a.py": "x"}).conferir()
    assert "inválido" in tl.TarefaLocal("x", pasta, testes={"../fora.py": "x"}, verificar="pytest").conferir()
    assert "conhecido" in tl.TarefaLocal("x", pasta, testes={"t/test_a.py": "x"}, verificar="rm -rf .").conferir()
    assert tl.TarefaLocal("x", pasta, testes={"tests/test_a.py": "x"}, verificar="python -m pytest").conferir() is None


def test_caminho_seguro_barra_saida_git_e_segredo(tmp_path):
    assert tl.caminho_seguro(tmp_path, "src/a.py") == (tmp_path / "src" / "a.py").resolve()
    for ruim in ("../x.py", ".git/config", "a/.git/hooks/x", ".env", "conf/credentials.json", ""):
        assert tl.caminho_seguro(tmp_path, ruim) is None


def test_implementa_ate_os_testes_passarem_e_nunca_muda_o_teste(tmp_path):
    pasta = repo(tmp_path)
    gerar, recebidas = modelo(
        arquivo("soma.py", "def soma(a, b):\n    return a - b\n") + arquivo("tests/test_soma.py", "def test_x():\n    pass\n"),
        arquivo("soma.py", "def soma(a, b):\n    return a + b\n"))
    avisos = []
    t = tl.TarefaLocal("implementar a soma", pasta, testes={"tests/test_soma.py": TESTE}, verificar="python -m pytest",
                       arquivos=["soma.py"], gerar=gerar, avisar=lambda tipo, tarefa, **e: avisos.append(tipo))
    assert t.conferir() is None
    t.rodar()
    assert t.estado == "pronta" and t.rodadas == 2, t.motivo
    assert (t.worktree / "tests" / "test_soma.py").read_text(encoding="utf-8") == TESTE   # o teste é do contrato
    assert "assert soma(2, 3) == 5" in recebidas[0]                # o contrato vai pro modelo
    assert "Saída dos testes" in recebidas[1]                      # a falha da rodada 1 voltou pro modelo
    assert git(t.worktree, "status", "--porcelain") == ""          # tudo commitado no branch
    assert git(t.worktree, "branch", "--show-current") == t.branch
    assert t.mudancas()["arquivos"] == ["soma.py"]
    assert git(pasta, "status", "--porcelain") in ("", "?? .claude/")   # (só a pasta do worktree aparece)
    assert (pasta / "soma.py").read_text(encoding="utf-8").count("NotImplementedError")   # o trabalho dele não mexe
    assert avisos[0] == "comecou" and avisos[-1] == "pronta"
    assert "worktree:" in t.descrever(completo=True) and "diff" in t.descrever(completo=True)


def test_desiste_depois_do_teto_e_deixa_a_tentativa_no_branch(tmp_path, monkeypatch):
    monkeypatch.setattr(tl, "MAX_RODADAS", 2)
    pasta = repo(tmp_path)
    gerar, _ = modelo(*[arquivo("soma.py", "def soma(a, b):\n    return 0\n")] * 2)
    t = tl.TarefaLocal("soma", pasta, testes={"tests/test_soma.py": TESTE}, verificar="python -m pytest", gerar=gerar)
    assert t.conferir() is None
    t.rodar()
    assert t.estado == "falhou" and "2 rodada" in t.motivo
    assert "Tentativa" in git(t.worktree, "log", "-1", "--format=%s")


def test_resposta_fora_do_formato_volta_como_aviso(tmp_path, monkeypatch):
    monkeypatch.setattr(tl, "MAX_RODADAS", 2)
    pasta = repo(tmp_path)
    gerar, recebidas = modelo("claro! a função soma é a+b", arquivo("soma.py", "def soma(a, b):\n    return a + b\n"))
    t = tl.TarefaLocal("soma", pasta, testes={"tests/test_soma.py": TESTE}, verificar="python -m pytest", gerar=gerar)
    t.conferir()
    t.rodar()
    assert t.estado == "pronta" and "nenhum arquivo veio" in recebidas[1]


def test_avulsa_sai_em_uma_rodada_sem_teste(tmp_path):
    pasta = repo(tmp_path)
    gerar, _ = modelo(arquivo("util.py", "def dobro(x):\n    return 2 * x\n"))
    t = tl.TarefaLocal("criar dobro", pasta, gerar=gerar)
    assert t.conferir() is None and not t.contrato
    t.rodar()
    assert t.estado == "pronta" and "avulsa" in t.motivo and t.rodadas == 1
    assert (t.worktree / "util.py").is_file()


def test_erro_no_caminho_vira_resultado_e_nao_derruba(tmp_path):
    pasta = repo(tmp_path)

    def quebra(mensagens):
        raise RuntimeError("o modelo local não ficou livre: jogo em tela cheia")
    t = tl.TarefaLocal("soma", pasta, testes={"tests/test_soma.py": TESTE}, verificar="python -m pytest", gerar=quebra)
    t.conferir()
    t.rodar()
    assert t.estado == "falhou" and "tela cheia" in t.motivo


@pytest.mark.skipif(sys.platform != "win32", reason="o MCP do Claudinho só roda no Windows")
def test_esperar_tarefa_le_o_estado_da_linha():
    import codigo_local_mcp as m
    assert m.ESTADO.match("[ab12cd34] LC Pedir: pronta (os testes passaram) · x · 1 min").group(1) == "pronta"
    assert m.ESTADO.match("[ab12cd34] a: b: rodando (rodada 1) · x").group(1) == "rodando"
    assert not m.ESTADO.match("o Claudinho não respondeu")
