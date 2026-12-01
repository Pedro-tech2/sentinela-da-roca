"""Geração de relatórios de eventos em Markdown e CSV."""

import csv
from datetime import date, datetime
from io import StringIO
from typing import Any, Dict, List, Optional, Tuple

from dashboard.dados import (
    NOMES_EVENTO,
    contagens_por_tipo,
    converter_data_hora,
    duracao_evento,
    filtrar_eventos,
    resumir_duracoes,
)


def _formatar_data_hora(valor: Optional[str]) -> str:
    """Apresenta data ISO em formato local ou indica evento em andamento.

    Args:
        valor: horário ISO, ou None para evento ainda aberto.
    """
    if valor is None:
        return "Em andamento"
    return converter_data_hora(valor).strftime("%d/%m/%Y %H:%M:%S")


def _formatar_duracao(segundos: int) -> str:
    """Converte segundos em uma duração legível por pessoas.

    Args:
        segundos: duração inteira a exibir.
    """
    dias, restante = divmod(max(0, segundos), 86400)
    horas, restante = divmod(restante, 3600)
    minutos, segundos_restantes = divmod(restante, 60)
    partes = []
    if dias:
        partes.append("{} d".format(dias))
    if horas:
        partes.append("{} h".format(horas))
    if minutos:
        partes.append("{} min".format(minutos))
    if segundos_restantes or not partes:
        partes.append("{} s".format(segundos_restantes))
    return " ".join(partes)


def gerar_relatorios(
    eventos: List[Dict[str, Any]],
    data_inicial: date,
    data_final: date,
    intervalo_segundos: int,
    agora: Optional[datetime] = None,
) -> Tuple[str, str]:
    """Gera os dois arquivos de evidência sem gravá-los no disco.

    Args:
        eventos: eventos que podem ser filtrados pelo início.
        data_inicial: primeiro dia incluído no relatório.
        data_final: último dia incluído no relatório.
        intervalo_segundos: frequência declarada de coleta do monitoramento.
        agora: instante opcional usado como referência para eventos abertos.

    Returns:
        Par ``(texto_markdown, texto_csv)`` pronto para download.

    Raises:
        ValueError: se o período for invertido ou o intervalo não for positivo.
    """
    if data_inicial > data_final:
        raise ValueError("A data inicial não pode ser posterior à data final.")
    if intervalo_segundos <= 0:
        raise ValueError("O intervalo de monitoramento deve ser maior que zero.")

    agora_local = agora or datetime.now().astimezone()
    eventos_periodo = filtrar_eventos(eventos, data_inicial, data_final)
    eventos_com_duracao = [
        (evento, duracao_evento(evento, agora_local))
        for evento in eventos_periodo
    ]
    total_segundos, _ = resumir_duracoes(eventos_periodo, agora_local)
    contagens = contagens_por_tipo(eventos_periodo)
    # O resumo prioriza duração; a tabela completa abaixo continua cronológica.
    maiores = sorted(
        eventos_com_duracao, key=lambda item: item[1], reverse=True
    )[:10]
    eventos_ordenados = sorted(
        eventos_com_duracao,
        key=lambda item: converter_data_hora(item[0]["inicio"]),
    )

    linhas_markdown = [
        "# Relatório de interrupções monitoradas",
        "",
        "**Período:** {} a {}".format(
            data_inicial.strftime("%d/%m/%Y"),
            data_final.strftime("%d/%m/%Y"),
        ),
        "**Gerado em:** {}".format(agora_local.strftime("%d/%m/%Y %H:%M:%S")),
        "**Intervalo de monitoramento:** a cada {} segundos.".format(
            intervalo_segundos
        ),
        "",
        "## Resumo",
        "",
        "- **Quantidade de eventos:** {}".format(len(eventos_periodo)),
        "- **Duração total fora do ar:** {}".format(
            _formatar_duracao(total_segundos)
        ),
        "- **Energia:** {} evento(s)".format(contagens["ENERGIA"]),
        "- **Roteador/Wi-Fi:** {} evento(s)".format(contagens["ROTEADOR"]),
        "- **Internet/operadora:** {} evento(s)".format(contagens["INTERNET"]),
        "",
        "Os dados deste documento foram coletados automaticamente pelo "
        "Sentinela da Roça. As durações são calculadas a partir das leituras "
        "registradas e podem variar conforme o intervalo de monitoramento.",
        "",
        "## Até 10 maiores interrupções",
        "",
        "| Tipo | Início | Fim | Duração |",
        "|---|---|---|---:|",
    ]

    if maiores:
        for evento, duracao in maiores:
            linhas_markdown.append(
                "| {} | {} | {} | {} |".format(
                    NOMES_EVENTO.get(evento["tipo"], evento["tipo"]),
                    _formatar_data_hora(evento["inicio"]),
                    _formatar_data_hora(evento["fim"]),
                    _formatar_duracao(duracao),
                )
            )
    else:
        linhas_markdown.append("| Nenhum evento no período | - | - | - |")

    linhas_markdown.extend(
        [
            "",
            "## Eventos do período",
            "",
            "| Tipo | Início | Fim | Duração | Situação |",
            "|---|---|---|---:|---|",
        ]
    )
    if eventos_ordenados:
        for evento, duracao in eventos_ordenados:
            situacao = "Em andamento" if evento["fim"] is None else "Encerrado"
            linhas_markdown.append(
                "| {} | {} | {} | {} | {} |".format(
                    NOMES_EVENTO.get(evento["tipo"], evento["tipo"]),
                    _formatar_data_hora(evento["inicio"]),
                    _formatar_data_hora(evento["fim"]),
                    _formatar_duracao(duracao),
                    situacao,
                )
            )
    else:
        linhas_markdown.append("| Nenhum evento no período | - | - | - | - |")

    csv_buffer = StringIO(newline="")
    escritor = csv.writer(csv_buffer, delimiter=";")
    escritor.writerow(
        ["tipo", "inicio", "fim", "duracao_segundos", "situacao"]
    )
    for evento, duracao in eventos_ordenados:
        escritor.writerow(
            [
                evento["tipo"],
                converter_data_hora(evento["inicio"]).isoformat(
                    timespec="seconds"
                ),
                (
                    converter_data_hora(evento["fim"]).isoformat(
                        timespec="seconds"
                    )
                    if evento["fim"] is not None
                    else ""
                ),
                duracao,
                "EM_ANDAMENTO" if evento["fim"] is None else "ENCERRADO",
            ]
        )

    return "\n".join(linhas_markdown) + "\n", csv_buffer.getvalue()
