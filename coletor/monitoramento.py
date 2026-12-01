"""Leitura da bateria, testes de rede e geração de dados simulados."""

import json
import logging
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime
from typing import Optional, Tuple

from coletor.config import Configuracao
from coletor.estados import Estado, Leitura


logger = logging.getLogger(__name__)


def ler_bateria() -> Tuple[bool, int]:
    """Consulta a bateria pelo Termux:API.

    Returns:
        Par ``(plugado, percentual)`` com o estado do carregador e carga.

    Raises:
        RuntimeError: se o comando não existir, falhar ou exceder o tempo limite.
        ValueError: se o JSON não contiver valores reconhecidos.
    """
    try:
        resultado = subprocess.run(
            ["termux-battery-status"],
            check=True,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except FileNotFoundError as erro:
        raise RuntimeError(
            "Comando termux-battery-status não encontrado. "
            "Instale o Termux:API e o pacote termux-api."
        ) from erro
    except subprocess.TimeoutExpired as erro:
        raise RuntimeError("A leitura da bateria excedeu o tempo limite.") from erro
    except subprocess.CalledProcessError as erro:
        raise RuntimeError(
            "termux-battery-status terminou com erro: {}".format(
                (erro.stderr or "").strip()
            )
        ) from erro

    try:
        dados = json.loads(resultado.stdout)
        conectado = dados["plugged"]
        percentual = dados["percentage"]
    except (json.JSONDecodeError, KeyError, TypeError) as erro:
        raise ValueError("Resposta inválida do comando termux-battery-status.") from erro

    if isinstance(conectado, bool):
        plugado = conectado
    elif isinstance(conectado, str):
        valor_conexao = conectado.strip().upper()
        if valor_conexao in ("", "UNPLUGGED", "NONE"):
            plugado = False
        elif valor_conexao.startswith("PLUGGED_"):
            plugado = True
        else:
            raise ValueError("Valor 'plugged' desconhecido: {}".format(conectado))
    else:
        raise ValueError("O campo 'plugged' da bateria tem formato inválido.")

    if isinstance(percentual, bool) or not isinstance(percentual, int):
        raise ValueError("O campo 'percentage' da bateria deve ser inteiro.")
    if not 0 <= percentual <= 100:
        raise ValueError("O percentual da bateria deve estar entre 0 e 100.")
    return plugado, percentual


def testar_host(host: str) -> bool:
    """Verifica se um host responde a um ping curto, sem abrir um shell.

    Args:
        host: endereço IP ou nome do host que será testado.

    Returns:
        True se ping terminar com sucesso; False em resposta negativa/timeout.

    Raises:
        RuntimeError: se o executável ping não estiver disponível.
    """
    if sys.platform == "win32":
        comando = ["ping", "-n", "1", "-w", "2000", host]
        timeout = 4
    else:
        comando = ["ping", "-c", "1", "-W", "2", host]
        timeout = 4

    try:
        resultado = subprocess.run(
            comando,
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
        )
    except FileNotFoundError as erro:
        raise RuntimeError("O comando ping não foi encontrado no sistema.") from erro
    except subprocess.TimeoutExpired:
        return False
    return resultado.returncode == 0


def coletar_leitura_real(configuracao: Configuracao) -> Leitura:
    """Lê sensores reais; sem carregador, não testa roteador nem internet.

    Args:
        configuracao: alvos de rede e opções carregados do ambiente.

    Returns:
        Leitura completa ou com campos de rede None se não foram testados.
    """
    agora = datetime.now().astimezone()
    plugado, percentual = ler_bateria()
    if not plugado:
        return Leitura(agora, False, percentual, None, None)

    roteador_ok = testar_host(configuracao.router_ip)
    if not roteador_ok:
        return Leitura(agora, True, percentual, False, None)

    internet_ok = testar_host(configuracao.host_internet)
    return Leitura(agora, True, percentual, True, internet_ok)


@dataclass
class Simulador:
    """Gera um ciclo repetível de estados para desenvolvimento no computador.

    Attributes:
        percentual_bateria: valor inicial e estado acumulado da carga simulada.
        contador: quantidade de leituras já produzidas.
    """

    percentual_bateria: int = 80
    contador: int = 0

    def proxima_leitura(self) -> Leitura:
        """Gera a próxima leitura do ciclo normal, roteador, internet e energia.

        Returns:
            Leitura simulada com horário local e nível de bateria atualizado.
        """
        ciclo = self.contador % 19
        self.contador += 1

        if ciclo < 5 or ciclo >= 14:
            estado = Estado.OK
        elif ciclo < 8:
            estado = Estado.ROTEADOR
        elif ciclo < 11:
            estado = Estado.INTERNET
        else:
            estado = Estado.ENERGIA

        if estado == Estado.ENERGIA:
            self.percentual_bateria = max(5, self.percentual_bateria - 1)
            return Leitura(datetime.now().astimezone(), False, self.percentual_bateria, None, None)

        self.percentual_bateria = min(100, self.percentual_bateria + 1)
        if estado == Estado.ROTEADOR:
            return Leitura(datetime.now().astimezone(), True, self.percentual_bateria, False, None)
        if estado == Estado.INTERNET:
            return Leitura(datetime.now().astimezone(), True, self.percentual_bateria, True, False)
        return Leitura(datetime.now().astimezone(), True, self.percentual_bateria, True, True)


def coletar_leitura(
    configuracao: Configuracao, simulador: Optional[Simulador] = None
) -> Leitura:
    """Escolhe entre sensores reais e a fonte de leituras simuladas.

    Args:
        configuracao: configurações do coletor, incluindo SIMULACAO.
        simulador: gerador necessário quando o modo de simulação está ativo.

    Returns:
        Leitura do ciclo atual.

    Raises:
        ValueError: se a simulação estiver ativa sem um Simulador.
    """
    if configuracao.simulacao:
        if simulador is None:
            raise ValueError("Modo simulação habilitado sem um simulador.")
        return simulador.proxima_leitura()
    return coletar_leitura_real(configuracao)
