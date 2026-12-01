"""Leitura e cálculos do dashboard sem dependência da interface."""

import sqlite3
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union


CaminhoBanco = Union[str, Path]
TIPOS_EVENTO = ("ENERGIA", "ROTEADOR", "INTERNET")
NOMES_EVENTO = {
    "ENERGIA": "Energia",
    "ROTEADOR": "Roteador/Wi-Fi",
    "INTERNET": "Internet/operadora",
}


def converter_data_hora(valor: str) -> datetime:
    """Interpreta texto ISO e converte o instante para o fuso local.

    Args:
        valor: data/hora ISO armazenada no banco, com ou sem sufixo Z.

    Returns:
        Objeto datetime com fuso local definido.
    """
    data_hora = datetime.fromisoformat(valor.replace("Z", "+00:00"))
    return data_hora.astimezone()


def carregar_dados(
    caminho: CaminhoBanco,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Lê eventos e leituras em modo somente leitura lógica.

    Args:
        caminho: arquivo SQLite a consultar.

    Returns:
        Par de listas: eventos e leituras, ambos como dicionários.

    Raises:
        FileNotFoundError: se o banco não existir no caminho informado.
        sqlite3.Error: se o arquivo não tiver estrutura SQLite esperada.
    """
    caminho_path = Path(caminho).expanduser()
    if not caminho_path.is_file():
        raise FileNotFoundError(
            "Banco SQLite não encontrado: {}".format(caminho_path)
        )

    conexao = sqlite3.connect(str(caminho_path))
    conexao.row_factory = sqlite3.Row
    try:
        eventos = [
            dict(linha)
            for linha in conexao.execute(
                "SELECT * FROM eventos ORDER BY inicio DESC, id DESC"
            ).fetchall()
        ]
        leituras = [
            dict(linha)
            for linha in conexao.execute(
                "SELECT * FROM leituras ORDER BY data_hora DESC, id DESC"
            ).fetchall()
        ]
    finally:
        conexao.close()
    return eventos, leituras


def filtrar_eventos(
    eventos: List[Dict[str, Any]], inicio: date, fim: date
) -> List[Dict[str, Any]]:
    """Seleciona eventos cuja data de início está dentro do período fechado.

    Args:
        eventos: linhas de eventos lidas do SQLite.
        inicio: primeiro dia incluído.
        fim: último dia incluído.

    Returns:
        Eventos que começaram entre inicio e fim, inclusive.
    """
    return [
        evento
        for evento in eventos
        if inicio <= converter_data_hora(evento["inicio"]).date() <= fim
    ]


def duracao_evento(
    evento: Dict[str, Any], agora: Optional[datetime] = None
) -> int:
    """Obtém duração encerrada ou calcula até agora para evento ainda aberto.

    Args:
        evento: linha do banco com início e duração, se encerrado.
        agora: instante de referência opcional para evento aberto.

    Returns:
        Duração em segundos, nunca negativa.
    """
    if evento["duracao_segundos"] is not None:
        return int(evento["duracao_segundos"])

    inicio = converter_data_hora(evento["inicio"])
    fim = agora or datetime.now().astimezone()
    if fim.tzinfo is None:
        fim = fim.astimezone()
    return max(0, int((fim - inicio).total_seconds()))


def contagens_por_tipo(
    eventos: List[Dict[str, Any]],
) -> Dict[str, int]:
    """Conta cada categoria e inclui tipos com contagem zero.

    Args:
        eventos: eventos já selecionados para o período desejado.

    Returns:
        Mapa entre código do tipo e quantidade de ocorrências.
    """
    contagens = {tipo: 0 for tipo in TIPOS_EVENTO}
    for evento in eventos:
        if evento["tipo"] in contagens:
            contagens[evento["tipo"]] += 1
    return contagens


def resumir_duracoes(
    eventos: List[Dict[str, Any]], agora: Optional[datetime] = None
) -> Tuple[int, float]:
    """Calcula duração acumulada e média dos eventos informados.

    Args:
        eventos: lista já filtrada para o período de interesse.
        agora: instante de referência para calcular eventos abertos.

    Returns:
        Par ``(total_segundos, media_segundos)``; zeros se a lista estiver vazia.
    """
    if not eventos:
        return 0, 0.0
    duracoes = [duracao_evento(evento, agora) for evento in eventos]
    return sum(duracoes), sum(duracoes) / len(duracoes)


def obter_estado_atual(
    eventos: List[Dict[str, Any]], leituras: List[Dict[str, Any]]
) -> Dict[str, Any]:
    """Determina o estado aberto ou, na ausência dele, a última leitura.

    Args:
        eventos: eventos do banco, incluindo os que ainda não terminaram.
        leituras: amostras do monitoramento.

    Returns:
        Dicionário com tipo, nome, horário e dados da leitura mais recente.

    Raises:
        ValueError: se mais de um evento estiver aberto ao mesmo tempo.
    """
    ultima_leitura = (
        max(leituras, key=lambda item: converter_data_hora(item["data_hora"]))
        if leituras
        else None
    )
    detalhes_leitura = {
        "bateria": (
            ultima_leitura["percentual_bateria"]
            if ultima_leitura is not None
            else None
        ),
        "plugado": (
            bool(ultima_leitura["plugado"])
            if ultima_leitura is not None
            else None
        ),
        "ultima_leitura": (
            converter_data_hora(ultima_leitura["data_hora"])
            if ultima_leitura is not None
            else None
        ),
    }

    abertos = [evento for evento in eventos if evento["fim"] is None]
    if len(abertos) > 1:
        raise ValueError("O banco possui mais de um evento aberto.")
    if abertos:
        evento = abertos[0]
        return {
            "tipo": evento["tipo"],
            "nome": NOMES_EVENTO.get(evento["tipo"], evento["tipo"]),
            "inicio": converter_data_hora(evento["inicio"]),
            "origem": "evento",
            **detalhes_leitura,
        }

    if ultima_leitura is None:
        return {
            "tipo": "SEM_DADOS",
            "nome": "Sem leituras",
            "inicio": None,
            **detalhes_leitura,
        }

    leitura = ultima_leitura
    if not leitura["plugado"]:
        tipo = "ENERGIA"
    elif leitura["roteador_ok"] == 0:
        tipo = "ROTEADOR"
    elif leitura["roteador_ok"] == 1 and leitura["internet_ok"] == 0:
        tipo = "INTERNET"
    elif leitura["roteador_ok"] == 1 and leitura["internet_ok"] == 1:
        tipo = "OK"
    else:
        tipo = "INDEFINIDO"

    nome = {
        "OK": "Tudo funcionando",
        "INDEFINIDO": "Estado não identificado",
        "SEM_DADOS": "Sem leituras",
    }.get(tipo, NOMES_EVENTO.get(tipo, tipo))
    return {
        "tipo": tipo,
        "nome": nome,
        "inicio": detalhes_leitura["ultima_leitura"],
        "origem": "leitura",
        **detalhes_leitura,
    }
