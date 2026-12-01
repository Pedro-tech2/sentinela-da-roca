"""Leitura e validação das configurações do projeto."""

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional


@dataclass(frozen=True)
class Configuracao:
    """Valores do projeto já convertidos para seus tipos Python.

    Os campos relacionados ao Telegram podem ficar vazios quando os alertas
    não forem usados. ``tarifa_kwh`` é usada apenas pelo dashboard de consumo.
    """

    router_ip: str
    intervalo_segundos: int
    host_internet: str
    telegram_bot_token: str
    telegram_chat_id: str
    simulacao: bool
    caminho_banco: Path
    tarifa_kwh: float = 0.0


def _ler_arquivo_env(caminho: Path) -> Dict[str, str]:
    """Lê pares CHAVE=VALOR sem instalar um pacote para arquivos .env.

    Args:
        caminho: arquivo de configuração a ser lido.

    Returns:
        Dicionário com os nomes e valores encontrados no arquivo.

    Raises:
        ValueError: se uma linha não puder ser interpretada como CHAVE=VALOR.
    """
    valores: Dict[str, str] = {}

    if not caminho.exists():
        return valores

    for numero_linha, linha in enumerate(
        caminho.read_text(encoding="utf-8").splitlines(), start=1
    ):
        linha = linha.strip()
        if not linha or linha.startswith("#"):
            continue
        if "=" not in linha:
            raise ValueError(
                "Configuração inválida na linha {} de {}".format(
                    numero_linha, caminho
                )
            )

        chave, valor = linha.split("=", 1)
        chave = chave.strip()
        valor = valor.strip()
        if not chave:
            raise ValueError(
                "Nome de configuração vazio na linha {} de {}".format(
                    numero_linha, caminho
                )
            )
        if len(valor) >= 2 and valor[0] == valor[-1] and valor[0] in ("'", '"'):
            valor = valor[1:-1]
        valores[chave] = valor

    return valores


def carregar_configuracao(caminho_env: Optional[Path] = None) -> Configuracao:
    """Carrega e valida as configurações do projeto.

    Args:
        caminho_env: caminho opcional para um arquivo .env alternativo.

    Returns:
        Configuracao com valores e tipos prontos para uso.

    Raises:
        ValueError: quando intervalo, simulação ou tarifa têm valores inválidos.
    """
    raiz_projeto = Path(__file__).resolve().parent.parent
    arquivo_env = caminho_env or raiz_projeto / ".env"

    valores = _ler_arquivo_env(arquivo_env)
    valores.update(os.environ)

    try:
        intervalo = int(valores.get("INTERVALO_SEGUNDOS", "60"))
    except ValueError as erro:
        raise ValueError("INTERVALO_SEGUNDOS deve ser um número inteiro.") from erro
    if intervalo <= 0:
        raise ValueError("INTERVALO_SEGUNDOS deve ser maior que zero.")

    valor_simulacao = valores.get("SIMULACAO", "0").strip()
    if valor_simulacao not in ("0", "1"):
        raise ValueError("SIMULACAO deve ser 0 ou 1.")

    try:
        tarifa_kwh = float(valores.get("TARIFA_KWH", "0").replace(",", "."))
    except ValueError as erro:
        raise ValueError("TARIFA_KWH deve ser um número.") from erro
    if tarifa_kwh < 0:
        raise ValueError("TARIFA_KWH deve ser maior ou igual a zero.")

    caminho_banco = Path(
        valores.get("DATABASE_PATH", str(raiz_projeto / "sentinela.db"))
    ).expanduser()
    if not caminho_banco.is_absolute():
        caminho_banco = (Path.cwd() / caminho_banco).resolve()

    return Configuracao(
        router_ip=valores.get("ROUTER_IP", "").strip(),
        intervalo_segundos=intervalo,
        host_internet=valores.get("HOST_INTERNET", "8.8.8.8").strip(),
        telegram_bot_token=valores.get("TELEGRAM_BOT_TOKEN", "").strip(),
        telegram_chat_id=valores.get("TELEGRAM_CHAT_ID", "").strip(),
        simulacao=valor_simulacao == "1",
        caminho_banco=caminho_banco,
        tarifa_kwh=tarifa_kwh,
    )
