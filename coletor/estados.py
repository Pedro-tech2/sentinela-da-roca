"""Classificação de leituras e confirmação de mudanças de estado."""

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import List, Optional


class Estado(Enum):
    OK = "OK"
    ENERGIA = "ENERGIA"
    ROTEADOR = "ROTEADOR"
    INTERNET = "INTERNET"


@dataclass(frozen=True)
class Leitura:
    """Valores observados em um ciclo do monitoramento.

    ``roteador_ok`` e ``internet_ok`` são None quando o teste correspondente
    não foi executado, por exemplo durante uma queda de energia.
    """

    data_hora: datetime
    plugado: bool
    percentual_bateria: int
    roteador_ok: Optional[bool]
    internet_ok: Optional[bool]


@dataclass(frozen=True)
class AcaoEvento:
    """Mudança confirmada que o código de I/O deve gravar no banco.

    ``acao`` vale ``abrir`` ou ``encerrar``; ``data_hora`` é o início
    confirmado da falha ou o instante de recuperação, conforme a ação.
    """

    acao: str
    estado: Estado
    data_hora: datetime


def classificar_estado(leitura: Leitura) -> Estado:
    """Aplica a prioridade energia, roteador, internet e estado normal.

    Args:
        leitura: amostra produzida pelo monitoramento.

    Returns:
        Estado mais específico que os valores conhecidos permitem determinar.

    Raises:
        ValueError: se faltar o resultado de rede necessário à classificação.
    """
    if not leitura.plugado:
        return Estado.ENERGIA
    if leitura.roteador_ok is None:
        raise ValueError("A leitura conectada precisa informar o estado do roteador.")
    if not leitura.roteador_ok:
        return Estado.ROTEADOR
    if leitura.internet_ok is None:
        raise ValueError("A leitura com roteador acessível precisa testar a internet.")
    if not leitura.internet_ok:
        return Estado.INTERNET
    return Estado.OK


class DetectorEventos:
    """Confirma falhas após duas leituras, sem acessar banco ou dispositivos.

    Args:
        estado_atual: estado persistido/restaurado antes de iniciar as leituras.
    """

    def __init__(self, estado_atual: Estado = Estado.OK) -> None:
        """Inicia o detector no estado conhecido, sem candidato de falha.

        Args:
            estado_atual: condição ativa restaurada do banco ou Estado.OK.
        """
        self.estado_atual = estado_atual
        self._candidato: Optional[Estado] = None
        self._leituras_candidato = 0
        self._inicio_candidato: Optional[datetime] = None

    def atualizar(self, estado_observado: Estado, data_hora: datetime) -> List[AcaoEvento]:
        """Incorpora uma observação e retorna as mudanças já confirmadas.

        Args:
            estado_observado: estado calculado a partir da leitura atual.
            data_hora: instante em que essa leitura foi coletada.

        Returns:
            Ações para abrir/encerrar eventos; lista vazia se ainda não houve
            uma transição confirmada.
        """
        if estado_observado == self.estado_atual:
            self._limpar_candidato()
            return []

        if estado_observado == Estado.OK:
            estado_anterior = self.estado_atual
            self.estado_atual = Estado.OK
            self._limpar_candidato()
            return [AcaoEvento("encerrar", estado_anterior, data_hora)]

        if estado_observado != self._candidato:
            self._candidato = estado_observado
            self._leituras_candidato = 1
            self._inicio_candidato = data_hora
            return []

        self._leituras_candidato += 1
        if self._leituras_candidato < 2:
            return []

        acoes: List[AcaoEvento] = []
        inicio = self._inicio_candidato or data_hora
        if self.estado_atual != Estado.OK:
            acoes.append(AcaoEvento("encerrar", self.estado_atual, inicio))
        acoes.append(AcaoEvento("abrir", estado_observado, inicio))
        self.estado_atual = estado_observado
        self._limpar_candidato()
        return acoes

    def _limpar_candidato(self) -> None:
        """Descarta uma falha ainda não confirmada pelo debounce."""
        self._candidato = None
        self._leituras_candidato = 0
        self._inicio_candidato = None
