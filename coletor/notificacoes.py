"""Formatação, fila e envio de alertas pelo Telegram."""

import logging
from datetime import datetime

import requests

from coletor.banco import (
    buscar_notificacoes_pendentes,
    marcar_notificacao_enviada,
)
from coletor.config import Configuracao
from coletor.estados import Estado


logger = logging.getLogger(__name__)
_aviso_configuracao_telegram_emitido = False

_NOMES_ESTADOS = {
    Estado.ENERGIA: "energia",
    Estado.ROTEADOR: "roteador/Wi-Fi",
    Estado.INTERNET: "internet/operadora",
}


def _formatar_horario(data_hora: datetime) -> str:
    """Formata o instante no fuso local para a mensagem ao usuário."""
    return data_hora.astimezone().strftime("%d/%m/%Y às %H:%M")


def formatar_abertura(estado: Estado, inicio: datetime) -> str:
    """Cria o texto enviado quando uma interrupção é confirmada.

    Args:
        estado: categoria da falha identificada.
        inicio: horário atribuído ao início da ocorrência.
    """
    nome = _NOMES_ESTADOS[estado]
    return "⚠️ Falha de {} detectada em {}.".format(
        nome, _formatar_horario(inicio)
    )


def formatar_fechamento(
    estado: Estado, inicio: datetime, fim: datetime
) -> str:
    """Cria a mensagem de recuperação com duração da interrupção.

    Args:
        estado: categoria do evento que foi encerrado.
        inicio: início salvo para o evento.
        fim: horário em que a normalização foi detectada.
    """
    nome = _NOMES_ESTADOS[estado]
    duracao = max(0, int((fim - inicio).total_seconds()))
    minutos, segundos = divmod(duracao, 60)
    return "✅ {} voltou em {} (ficou fora {} min {} s).".format(
        nome, _formatar_horario(fim), minutos, segundos
    )


def formatar_alerta_bateria(percentual: int) -> str:
    """Monta o alerta de carga baixa do celular sem carregamento.

    Args:
        percentual: nível de carga observado, em porcentagem.
    """
    return "🔋 Atenção: bateria do celular em {}% e sem carregamento.".format(
        percentual
    )


def enviar_mensagem(configuracao: Configuracao, mensagem: str) -> bool:
    """Envia mensagem ao Telegram sem registrar token ou URL em logs.

    Args:
        configuracao: contém token e chat ID lidos do ambiente.
        mensagem: texto a ser entregue ao chat configurado.

    Returns:
        True apenas quando a API confirma o envio; caso contrário False.
    """
    global _aviso_configuracao_telegram_emitido
    token = configuracao.telegram_bot_token
    chat_id = configuracao.telegram_chat_id
    if not token or not chat_id:
        if not _aviso_configuracao_telegram_emitido:
            logger.warning(
                "Telegram não configurado; mensagens serão mantidas na fila."
            )
            _aviso_configuracao_telegram_emitido = True
        return False

    url = "https://api.telegram.org/bot{}/sendMessage".format(token)
    try:
        resposta = requests.post(
            url,
            json={"chat_id": chat_id, "text": mensagem},
            timeout=10,
        )
        resposta.raise_for_status()
        dados = resposta.json()
    except requests.RequestException as erro:
        logger.error(
            "Falha de comunicação com a API do Telegram (%s).",
            type(erro).__name__,
        )
        return False
    except ValueError as erro:
        logger.error(
            "Resposta inválida recebida da API do Telegram (%s).",
            type(erro).__name__,
        )
        return False

    if not isinstance(dados, dict) or dados.get("ok") is not True:
        logger.error("Telegram recusou a mensagem; resposta não registrada.")
        return False
    return True


def enviar_fila_pendente(
    caminho_banco: str, configuracao: Configuracao
) -> int:
    """Entrega notificações pendentes pela ordem e para na primeira falha.

    Args:
        caminho_banco: arquivo SQLite com a fila persistente.
        configuracao: credenciais do Telegram e demais configurações.

    Returns:
        Quantidade de notificações confirmadas durante esta chamada.
    """
    enviadas = 0
    for notificacao in buscar_notificacoes_pendentes(caminho_banco):
        if not enviar_mensagem(configuracao, notificacao["mensagem"]):
            break
        marcar_notificacao_enviada(caminho_banco, notificacao["id"])
        enviadas += 1
    return enviadas


def chave_alerta_bateria(inicio: datetime) -> str:
    """Cria chave estável para não enfileirar repetidamente a mesma ocorrência.

    Args:
        inicio: instante em que começou a ocorrência de bateria baixa.
    """
    return "bateria:{}".format(inicio.isoformat(timespec="seconds"))
