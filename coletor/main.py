"""Ponto de entrada do coletor Sentinela da Roça."""

import logging
import time
from datetime import datetime
from typing import Optional

from coletor.banco import (
    buscar_evento,
    buscar_eventos,
    criar_banco,
    enfileirar_notificacao_bateria,
    encerrar_evento,
    inserir_evento,
    inserir_leitura,
)
from coletor.config import Configuracao, carregar_configuracao
from coletor.estados import DetectorEventos, Estado, classificar_estado
from coletor.monitoramento import Simulador, coletar_leitura
from coletor.notificacoes import (
    chave_alerta_bateria,
    enviar_fila_pendente,
    formatar_abertura,
    formatar_alerta_bateria,
    formatar_fechamento,
)


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)
logger = logging.getLogger(__name__)


def _restaurar_evento_aberto(configuracao: Configuracao) -> tuple:
    """Reconstrói o detector a partir do evento aberto que está no SQLite.

    Args:
        configuracao: caminho do banco a consultar.

    Returns:
        Par com o detector restaurado e o ID do evento aberto, se existir.

    Raises:
        RuntimeError: se houver vários eventos abertos ou tipo desconhecido.
    """
    eventos_abertos = buscar_eventos(configuracao.caminho_banco, somente_abertos=True)
    if len(eventos_abertos) > 1:
        raise RuntimeError(
            "O banco contém mais de um evento aberto; corrija os dados antes de iniciar."
        )
    if not eventos_abertos:
        return DetectorEventos(), None

    evento = eventos_abertos[0]
    try:
        estado = Estado(evento["tipo"])
    except ValueError as erro:
        raise RuntimeError(
            "O banco contém um tipo de evento aberto desconhecido: {}".format(
                evento["tipo"]
            )
        ) from erro
    logger.info("Evento aberto restaurado: %s (id %s)", estado.value, evento["id"])
    return DetectorEventos(estado), evento["id"]


def _validar_configuracao(configuracao: Configuracao) -> None:
    """Valida os endereços de rede necessários fora do modo simulado.

    Args:
        configuracao: configurações a validar antes de abrir o loop.
    """
    if configuracao.simulacao:
        return
    if not configuracao.router_ip:
        raise ValueError("Configure ROUTER_IP no arquivo .env antes de iniciar.")
    if not configuracao.host_internet:
        raise ValueError("Configure HOST_INTERNET no arquivo .env antes de iniciar.")


def _processar_leitura(
    configuracao: Configuracao,
    detector: DetectorEventos,
    evento_aberto_id: Optional[int],
    simulador: Optional[Simulador],
    bateria_baixa_avisada: bool,
) -> tuple:
    """Executa um ciclo: coleta, persiste, detecta eventos e tenta alertas.

    Args:
        configuracao: caminhos, intervalo e credenciais do projeto.
        detector: detector puro que guarda o estado já confirmado.
        evento_aberto_id: evento atual no banco, ou None se não há evento.
        simulador: fonte de leituras falsas quando SIMULACAO=1.
        bateria_baixa_avisada: evita repetir alerta durante a mesma condição.

    Returns:
        Par atualizado com o ID de evento aberto e o estado do alerta de bateria.
    """
    leitura = coletar_leitura(configuracao, simulador)
    inserir_leitura(
        configuracao.caminho_banco,
        leitura.plugado,
        leitura.percentual_bateria,
        leitura.roteador_ok,
        leitura.internet_ok,
        leitura.data_hora,
    )

    estado = classificar_estado(leitura)
    logger.info(
        "Leitura: estado=%s plugado=%s bateria=%s%% roteador=%s internet=%s",
        estado.value,
        leitura.plugado,
        leitura.percentual_bateria,
        leitura.roteador_ok,
        leitura.internet_ok,
    )

    if not leitura.plugado and leitura.percentual_bateria < 20:
        if not bateria_baixa_avisada:
            enfileirar_notificacao_bateria(
                configuracao.caminho_banco,
                chave_alerta_bateria(leitura.data_hora),
                formatar_alerta_bateria(leitura.percentual_bateria),
            )
            logger.warning(
                "Bateria abaixo de 20% sem carregamento; alerta colocado na fila."
            )
            bateria_baixa_avisada = True
    else:
        bateria_baixa_avisada = False

    for acao in detector.atualizar(estado, leitura.data_hora):
        if acao.acao == "encerrar":
            if evento_aberto_id is None:
                raise RuntimeError("Detector tentou encerrar um evento inexistente.")
            evento = buscar_evento(configuracao.caminho_banco, evento_aberto_id)
            if evento is None:
                raise RuntimeError(
                    "Evento aberto não encontrado: {}".format(evento_aberto_id)
                )
            encerrar_evento(
                configuracao.caminho_banco,
                evento_aberto_id,
                acao.data_hora,
                formatar_fechamento(
                    acao.estado,
                    datetime.fromisoformat(evento["inicio"]),
                    acao.data_hora,
                ),
            )
            logger.info("Evento encerrado: %s", acao.estado.value)
            evento_aberto_id = None
        elif acao.acao == "abrir":
            if evento_aberto_id is not None:
                raise RuntimeError("Detector tentou abrir um segundo evento.")
            evento_aberto_id = inserir_evento(
                configuracao.caminho_banco,
                acao.estado.value,
                acao.data_hora,
                formatar_abertura(acao.estado, acao.data_hora),
            )
            logger.warning("Evento aberto: %s", acao.estado.value)
        else:
            raise RuntimeError("Ação de evento desconhecida: {}".format(acao.acao))

    if leitura.internet_ok is True:
        enviar_fila_pendente(configuracao.caminho_banco, configuracao)

    return evento_aberto_id, bateria_baixa_avisada


def executar(configuracao: Optional[Configuracao] = None) -> None:
    """Prepara banco e detector e executa o monitoramento continuamente.

    Args:
        configuracao: configurações opcionais; se ausentes, lê o arquivo .env.
    """
    configuracao = configuracao or carregar_configuracao()
    _validar_configuracao(configuracao)
    criar_banco(configuracao.caminho_banco)
    detector, evento_aberto_id = _restaurar_evento_aberto(configuracao)
    simulador = Simulador() if configuracao.simulacao else None
    bateria_baixa_avisada = False

    logger.info(
        "Coletor iniciado em modo %s; intervalo de %s segundos.",
        "simulação" if configuracao.simulacao else "real",
        configuracao.intervalo_segundos,
    )

    while True:
        try:
            evento_aberto_id, bateria_baixa_avisada = _processar_leitura(
                configuracao,
                detector,
                evento_aberto_id,
                simulador,
                bateria_baixa_avisada,
            )
        except Exception:
            # Uma falha isolada de leitura não deve encerrar o monitoramento.
            logger.exception("Falha nesta leitura; o coletor tentará novamente.")
        time.sleep(configuracao.intervalo_segundos)


def main() -> None:
    """Inicia o coletor e transforma Ctrl+C em encerramento normal."""
    try:
        executar()
    except KeyboardInterrupt:
        logger.info("Coletor interrompido pelo usuário.")


if __name__ == "__main__":
    main()
