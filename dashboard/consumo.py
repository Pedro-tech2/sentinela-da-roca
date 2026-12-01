"""Cálculos puros para registros e consolidação de consumo de energia."""

from typing import Any, Dict, Iterable, List


def watts_para_kwh(potencia_watts: float, horas_uso: float) -> float:
    """Converte potência e tempo de uso em energia consumida.

    Args:
        potencia_watts: potência nominal do aparelho em watts.
        horas_uso: tempo em que o aparelho foi utilizado, em horas.

    Returns:
        Consumo estimado em quilowatt-hora.

    Raises:
        ValueError: se potência ou tempo forem negativos.
    """
    if potencia_watts < 0:
        raise ValueError("A potência em watts deve ser maior ou igual a zero.")
    if horas_uso < 0:
        raise ValueError("O tempo de uso deve ser maior ou igual a zero.")
    return (potencia_watts * horas_uso) / 1000.0


def calcular_consumo_por_leitura(
    leitura_atual: float, leitura_anterior: float
) -> float:
    """Calcula consumo como diferença entre duas leituras acumuladas.

    Args:
        leitura_atual: valor atual exibido pelo medidor em kWh.
        leitura_anterior: valor anterior usado como referência em kWh.

    Returns:
        Energia consumida entre as duas leituras, em kWh.

    Raises:
        ValueError: se houver valor negativo ou a leitura atual regredir.
    """
    if leitura_atual < 0 or leitura_anterior < 0:
        raise ValueError("As leituras do medidor devem ser maiores ou iguais a zero.")
    if leitura_atual < leitura_anterior:
        raise ValueError(
            "A leitura atual não pode ser menor que a leitura anterior do medidor."
        )
    return float(leitura_atual - leitura_anterior)


def consolidar_consumo(
    registros: Iterable[Dict[str, Any]],
    periodicidade: str,
    tarifa_kwh: float,
) -> Dict[str, float]:
    """Resume registros de uma periodicidade e estima o custo.

    Args:
        registros: registros do banco, cada um com tipo e consumo em kWh.
        periodicidade: DIARIO, SEMANAL ou MENSAL a consolidar.
        tarifa_kwh: custo de cada kWh na moeda local.

    Returns:
        Dicionário com consumo total, média por registro e custo estimado.

    Raises:
        ValueError: se periodicidade for desconhecida ou a tarifa for negativa.
    """
    if periodicidade not in ("DIARIO", "SEMANAL", "MENSAL"):
        raise ValueError("Periodicidade inválida: {}".format(periodicidade))
    if tarifa_kwh < 0:
        raise ValueError("A tarifa de energia deve ser maior ou igual a zero.")

    itens: List[Dict[str, Any]] = [
        registro
        for registro in registros
        if registro["periodicidade"] == periodicidade
    ]
    if not itens:
        return {
            "consumo_kwh": 0.0,
            "media_kwh": 0.0,
            "custo_estimado": 0.0,
        }

    consumo = sum(float(registro["consumo_kwh"]) for registro in itens)
    return {
        "consumo_kwh": float(consumo),
        "media_kwh": float(consumo / len(itens)),
        "custo_estimado": float(consumo * tarifa_kwh),
    }
