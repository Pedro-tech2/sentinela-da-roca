"""Criação e operações básicas no banco SQLite."""

import sqlite3
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Union


CaminhoBanco = Union[str, Path]
TiposEvento = ("ENERGIA", "ROTEADOR", "INTERNET")


@contextmanager
def _conexao(caminho: CaminhoBanco) -> Iterator[sqlite3.Connection]:
    """Abre uma conexão e garante commit ou rollback e fechamento.

    Args:
        caminho: caminho para o arquivo SQLite.

    Yields:
        Conexão com resultados acessíveis também pelo nome das colunas.
    """
    conexao = sqlite3.connect(str(caminho))
    conexao.row_factory = sqlite3.Row
    try:
        with conexao:
            yield conexao
    finally:
        conexao.close()


def _agora_iso() -> str:
    """Retorna o horário local atual no formato ISO com fuso."""
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _para_iso(valor: Optional[Union[datetime, str]]) -> str:
    """Normaliza data/hora para texto ISO, usando agora quando omitida.

    Args:
        valor: data/hora, texto ISO já pronto ou None.

    Returns:
        Data/hora serializada para armazenar no SQLite.
    """
    if valor is None:
        return _agora_iso()
    if isinstance(valor, datetime):
        return valor.isoformat(timespec="seconds")
    return valor


def criar_banco(caminho: CaminhoBanco) -> None:
    """Cria o arquivo, tabelas e índices sem apagar dados existentes.

    Args:
        caminho: destino do banco SQLite; diretórios pais são criados.
    """
    caminho_path = Path(caminho)
    caminho_path.parent.mkdir(parents=True, exist_ok=True)

    with _conexao(caminho_path) as conexao:
        conexao.executescript(
            """
            CREATE TABLE IF NOT EXISTS leituras (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                data_hora TEXT NOT NULL,
                plugado INTEGER NOT NULL CHECK (plugado IN (0, 1)),
                percentual_bateria INTEGER NOT NULL
                    CHECK (percentual_bateria BETWEEN 0 AND 100),
                roteador_ok INTEGER CHECK (
                    roteador_ok IS NULL OR roteador_ok IN (0, 1)
                ),
                internet_ok INTEGER CHECK (
                    internet_ok IS NULL OR internet_ok IN (0, 1)
                )
            );

            CREATE TABLE IF NOT EXISTS eventos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tipo TEXT NOT NULL
                    CHECK (tipo IN ('ENERGIA', 'ROTEADOR', 'INTERNET')),
                inicio TEXT NOT NULL,
                fim TEXT,
                duracao_segundos INTEGER
                    CHECK (duracao_segundos IS NULL OR duracao_segundos >= 0),
                notificado INTEGER NOT NULL DEFAULT 0
                    CHECK (notificado IN (0, 1))
            );

            CREATE TABLE IF NOT EXISTS fila_notificacoes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                evento_id INTEGER REFERENCES eventos(id),
                tipo TEXT NOT NULL
                    CHECK (tipo IN ('ABERTURA', 'FECHAMENTO', 'BATERIA')),
                chave TEXT NOT NULL UNIQUE,
                mensagem TEXT NOT NULL,
                criado_em TEXT NOT NULL,
                enviado_em TEXT
            );

            CREATE TABLE IF NOT EXISTS consumo_energia (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                data_registro TEXT NOT NULL,
                periodicidade TEXT NOT NULL
                    CHECK (periodicidade IN ('DIARIO', 'SEMANAL', 'MENSAL')),
                consumo_kwh REAL NOT NULL CHECK (consumo_kwh >= 0),
                leitura_medidor REAL
                    CHECK (leitura_medidor IS NULL OR leitura_medidor >= 0),
                observacao TEXT
            );

            CREATE INDEX IF NOT EXISTS idx_leituras_data_hora
                ON leituras (data_hora);
            CREATE INDEX IF NOT EXISTS idx_eventos_inicio
                ON eventos (inicio);
            CREATE INDEX IF NOT EXISTS idx_fila_notificacoes_pendente
                ON fila_notificacoes (enviado_em, id);
            CREATE INDEX IF NOT EXISTS idx_consumo_energia_periodo
                ON consumo_energia (periodicidade, data_registro);
            """
        )


def inserir_leitura(
    caminho: CaminhoBanco,
    plugado: bool,
    percentual_bateria: int,
    roteador_ok: Optional[bool],
    internet_ok: Optional[bool],
    data_hora: Optional[Union[datetime, str]] = None,
) -> int:
    """Grava uma amostra dos sensores e retorna seu identificador.

    Args:
        caminho: arquivo SQLite.
        plugado: se o carregador está conectado ao celular.
        percentual_bateria: nível da bateria entre 0 e 100.
        roteador_ok: resultado do teste do roteador; None quando não testado.
        internet_ok: resultado do teste externo; None quando não testado.
        data_hora: momento da leitura; se omitido, usa o horário local atual.

    Returns:
        Identificador da nova leitura.
    """
    with _conexao(caminho) as conexao:
        cursor = conexao.execute(
            """
            INSERT INTO leituras (
                data_hora, plugado, percentual_bateria, roteador_ok, internet_ok
            )
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                _para_iso(data_hora),
                int(plugado),
                percentual_bateria,
                None if roteador_ok is None else int(roteador_ok),
                None if internet_ok is None else int(internet_ok),
            ),
        )
        return int(cursor.lastrowid)


def buscar_leituras(
    caminho: CaminhoBanco, limite: Optional[int] = None
) -> List[Dict[str, Any]]:
    """Consulta leituras da mais recente para a mais antiga.

    Args:
        caminho: arquivo SQLite.
        limite: máximo de linhas; None retorna todas as leituras.

    Returns:
        Lista de linhas convertidas em dicionários.

    Raises:
        ValueError: se o limite fornecido não for positivo.
    """
    consulta = "SELECT * FROM leituras ORDER BY data_hora DESC, id DESC"
    parametros: tuple = ()
    if limite is not None:
        if limite <= 0:
            raise ValueError("O limite deve ser maior que zero.")
        consulta += " LIMIT ?"
        parametros = (limite,)

    with _conexao(caminho) as conexao:
        linhas = conexao.execute(consulta, parametros).fetchall()
    return [dict(linha) for linha in linhas]


def inserir_evento(
    caminho: CaminhoBanco,
    tipo: str,
    inicio: Optional[Union[datetime, str]] = None,
    mensagem_abertura: Optional[str] = None,
) -> int:
    """Abre uma ocorrência e, se informada, enfileira seu alerta inicial.

    Args:
        caminho: arquivo SQLite.
        tipo: ENERGIA, ROTEADOR ou INTERNET.
        inicio: instante em que a falha foi confirmada.
        mensagem_abertura: texto opcional para a fila de notificações.

    Returns:
        Identificador do evento recém-criado.

    Raises:
        ValueError: se o tipo de evento não for reconhecido.
    """
    if tipo not in TiposEvento:
        raise ValueError("Tipo de evento inválido: {}".format(tipo))

    with _conexao(caminho) as conexao:
        cursor = conexao.execute(
            "INSERT INTO eventos (tipo, inicio) VALUES (?, ?)",
            (tipo, _para_iso(inicio)),
        )
        evento_id = int(cursor.lastrowid)
        if mensagem_abertura:
            conexao.execute(
                """
                INSERT INTO fila_notificacoes (
                    evento_id, tipo, chave, mensagem, criado_em
                )
                VALUES (?, 'ABERTURA', ?, ?, ?)
                """,
                (
                    evento_id,
                    "evento:{}:abertura".format(evento_id),
                    mensagem_abertura,
                    _agora_iso(),
                ),
            )
        return evento_id


def encerrar_evento(
    caminho: CaminhoBanco,
    evento_id: int,
    fim: Optional[Union[datetime, str]] = None,
    mensagem_fechamento: Optional[str] = None,
) -> None:
    """Fecha um evento aberto, calcula a duração e enfileira o alerta final.

    Args:
        caminho: arquivo SQLite.
        evento_id: identificador do evento que será encerrado.
        fim: instante de recuperação; se omitido, usa o horário local atual.
        mensagem_fechamento: texto opcional para a fila de notificações.

    Raises:
        ValueError: se o evento não existir ou já estiver encerrado.
    """
    fim_iso = _para_iso(fim)

    with _conexao(caminho) as conexao:
        linha = conexao.execute(
            "SELECT inicio, fim FROM eventos WHERE id = ?", (evento_id,)
        ).fetchone()
        if linha is None:
            raise ValueError("Evento não encontrado: {}".format(evento_id))
        if linha["fim"] is not None:
            raise ValueError("O evento {} já está encerrado.".format(evento_id))

        inicio = datetime.fromisoformat(linha["inicio"])
        fim_data = datetime.fromisoformat(fim_iso)
        duracao = max(0, int((fim_data - inicio).total_seconds()))
        conexao.execute(
            "UPDATE eventos SET fim = ?, duracao_segundos = ? WHERE id = ?",
            (fim_iso, duracao, evento_id),
        )
        if mensagem_fechamento:
            conexao.execute(
                """
                INSERT INTO fila_notificacoes (
                    evento_id, tipo, chave, mensagem, criado_em
                )
                VALUES (?, 'FECHAMENTO', ?, ?, ?)
                """,
                (
                    evento_id,
                    "evento:{}:fechamento".format(evento_id),
                    mensagem_fechamento,
                    _agora_iso(),
                ),
            )


def enfileirar_notificacao_bateria(
    caminho: CaminhoBanco, chave: str, mensagem: str
) -> None:
    """Guarda alerta de bateria sem duplicar uma chave já registrada.

    Args:
        caminho: arquivo SQLite.
        chave: identificador estável da ocorrência de bateria baixa.
        mensagem: texto a enviar quando houver conectividade.
    """
    with _conexao(caminho) as conexao:
        conexao.execute(
            """
            INSERT OR IGNORE INTO fila_notificacoes (
                tipo, chave, mensagem, criado_em
            )
            VALUES ('BATERIA', ?, ?, ?)
            """,
            (chave, mensagem, _agora_iso()),
        )


def buscar_notificacoes_pendentes(
    caminho: CaminhoBanco,
) -> List[Dict[str, Any]]:
    """Retorna mensagens ainda não confirmadas pelo Telegram, em ordem.

    Args:
        caminho: arquivo SQLite.

    Returns:
        Lista de notificações sem horário de envio.
    """
    with _conexao(caminho) as conexao:
        linhas = conexao.execute(
            """
            SELECT * FROM fila_notificacoes
            WHERE enviado_em IS NULL
            ORDER BY id
            """
        ).fetchall()
    return [dict(linha) for linha in linhas]


def marcar_notificacao_enviada(
    caminho: CaminhoBanco, notificacao_id: int
) -> None:
    """Confirma o envio e atualiza o evento quando todos os alertas terminaram.

    Args:
        caminho: arquivo SQLite.
        notificacao_id: identificador da mensagem confirmada pelo Telegram.

    Raises:
        ValueError: se a notificação não existir.
    """
    with _conexao(caminho) as conexao:
        linha = conexao.execute(
            "SELECT evento_id FROM fila_notificacoes WHERE id = ?",
            (notificacao_id,),
        ).fetchone()
        if linha is None:
            raise ValueError(
                "Notificação não encontrada: {}".format(notificacao_id)
            )
        conexao.execute(
            """
            UPDATE fila_notificacoes
            SET enviado_em = ?
            WHERE id = ? AND enviado_em IS NULL
            """,
            (_agora_iso(), notificacao_id),
        )
        evento_id = linha["evento_id"]
        if evento_id is not None:
            conexao.execute(
                """
                UPDATE eventos
                SET notificado = 1
                WHERE id = ?
                  AND fim IS NOT NULL
                  AND NOT EXISTS (
                      SELECT 1 FROM fila_notificacoes
                      WHERE evento_id = ? AND enviado_em IS NULL
                  )
                """,
                (evento_id, evento_id),
            )


def buscar_eventos(
    caminho: CaminhoBanco, somente_abertos: bool = False
) -> List[Dict[str, Any]]:
    """Consulta eventos, opcionalmente limitando-se aos que seguem abertos.

    Args:
        caminho: arquivo SQLite.
        somente_abertos: se True, retorna apenas eventos sem horário final.

    Returns:
        Lista de eventos em ordem decrescente de início.
    """
    consulta = "SELECT * FROM eventos"
    if somente_abertos:
        consulta += " WHERE fim IS NULL"
    consulta += " ORDER BY inicio DESC, id DESC"

    with _conexao(caminho) as conexao:
        linhas = conexao.execute(consulta).fetchall()
    return [dict(linha) for linha in linhas]


def buscar_evento(caminho: CaminhoBanco, evento_id: int) -> Optional[Dict[str, Any]]:
    """Busca um único evento pelo identificador.

    Args:
        caminho: arquivo SQLite.
        evento_id: identificador do evento.

    Returns:
        Dicionário do evento ou None quando não for encontrado.
    """
    with _conexao(caminho) as conexao:
        linha = conexao.execute(
            "SELECT * FROM eventos WHERE id = ?", (evento_id,)
        ).fetchone()
    return None if linha is None else dict(linha)


PeriodictidadeConsumo = ("DIARIO", "SEMANAL", "MENSAL")


def inserir_consumo_energia(
    caminho: CaminhoBanco,
    periodicidade: str,
    consumo_kwh: float,
    data_registro: Optional[Union[datetime, str]] = None,
    leitura_medidor: Optional[float] = None,
    observacao: Optional[str] = None,
) -> int:
    """Salva consumo de energia e devolve o identificador criado.

    Args:
        caminho: arquivo SQLite.
        periodicidade: DIARIO, SEMANAL ou MENSAL.
        consumo_kwh: consumo do período em quilowatt-hora.
        data_registro: instante do registro; se omitido, usa agora.
        leitura_medidor: leitura acumulada opcional do medidor.
        observacao: anotação opcional, armazenada sem espaços nas extremidades.

    Returns:
        Identificador do registro salvo.

    Raises:
        ValueError: se periodicidade, consumo ou leitura forem inválidos.
    """
    if periodicidade not in PeriodictidadeConsumo:
        raise ValueError("Periodicidade inválida: {}".format(periodicidade))
    if not isinstance(consumo_kwh, (int, float)) or consumo_kwh < 0:
        raise ValueError("O consumo em kWh deve ser maior ou igual a zero.")
    if leitura_medidor is not None and (
        not isinstance(leitura_medidor, (int, float)) or leitura_medidor < 0
    ):
        raise ValueError("A leitura do medidor deve ser maior ou igual a zero.")

    with _conexao(caminho) as conexao:
        cursor = conexao.execute(
            """
            INSERT INTO consumo_energia (
                data_registro, periodicidade, consumo_kwh,
                leitura_medidor, observacao
            )
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                _para_iso(data_registro),
                periodicidade,
                float(consumo_kwh),
                None if leitura_medidor is None else float(leitura_medidor),
                observacao.strip() if observacao and observacao.strip() else None,
            ),
        )
        return int(cursor.lastrowid)


def listar_consumo_energia(
    caminho: CaminhoBanco,
    periodicidade: Optional[str] = None,
    data_inicial: Optional[Union[date, datetime, str]] = None,
    data_final: Optional[Union[date, datetime, str]] = None,
) -> List[Dict[str, Any]]:
    """Lista registros de consumo com filtros opcionais.

    Args:
        caminho: arquivo SQLite.
        periodicidade: DIARIO, SEMANAL ou MENSAL; None não filtra por tipo.
        data_inicial: primeiro dia incluído no resultado.
        data_final: último dia incluído no resultado.

    Returns:
        Registros em ordem decrescente de data.

    Raises:
        ValueError: se a periodicidade não for aceita.
    """
    if periodicidade is not None and periodicidade not in PeriodictidadeConsumo:
        raise ValueError("Periodicidade inválida: {}".format(periodicidade))

    consulta = "SELECT * FROM consumo_energia"
    parametros: List[Any] = []
    filtros: List[str] = []

    if periodicidade is not None:
        filtros.append("periodicidade = ?")
        parametros.append(periodicidade)

    def _texto_data(valor: Union[date, datetime, str]) -> str:
        """Reduz cada filtro ao dia ISO para compará-lo com data_registro."""
        if isinstance(valor, datetime):
            return valor.date().isoformat()
        if isinstance(valor, date):
            return valor.isoformat()
        return valor.strip()[:10]

    if data_inicial is not None:
        filtros.append("substr(data_registro, 1, 10) >= ?")
        parametros.append(_texto_data(data_inicial))
    if data_final is not None:
        filtros.append("substr(data_registro, 1, 10) <= ?")
        parametros.append(_texto_data(data_final))

    if filtros:
        consulta += " WHERE " + " AND ".join(filtros)
    consulta += " ORDER BY data_registro DESC, id DESC"

    with _conexao(caminho) as conexao:
        linhas = conexao.execute(consulta, tuple(parametros)).fetchall()
    return [dict(linha) for linha in linhas]


def remover_consumo_energia(caminho: CaminhoBanco, consumo_id: int) -> bool:
    """Remove um registro pelo ID, sem erro quando o ID não existe.

    Args:
        caminho: arquivo SQLite.
        consumo_id: identificador do registro a remover.

    Returns:
        True se uma linha foi removida; False se não havia esse ID.
    """
    with _conexao(caminho) as conexao:
        cursor = conexao.execute(
            "DELETE FROM consumo_energia WHERE id = ?", (consumo_id,)
        )
        return cursor.rowcount > 0
