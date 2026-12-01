"""Testes dos cálculos e do registro SQLite de consumo de energia."""

import tempfile
import unittest
from datetime import date
from pathlib import Path

from coletor.banco import (
    criar_banco,
    inserir_consumo_energia,
    listar_consumo_energia,
    remover_consumo_energia,
)
from dashboard.consumo import (
    calcular_consumo_por_leitura,
    consolidar_consumo,
    watts_para_kwh,
)


class TestConsumo(unittest.TestCase):
    """Testa conversões e validações das funções puras de consumo."""

    def test_converte_watts_e_horas_para_kwh(self):
        """Confere a conversão de potência e duração para energia."""
        self.assertAlmostEqual(watts_para_kwh(1500, 2), 3.0)

    def test_converte_zero(self):
        """Aceita potência zero sem produzir consumo."""
        self.assertEqual(watts_para_kwh(0, 10), 0.0)

    def test_rejeita_valores_negativos(self):
        """Rejeita potência ou tempo negativos."""
        with self.assertRaises(ValueError):
            watts_para_kwh(-100, 2)
        with self.assertRaises(ValueError):
            watts_para_kwh(100, -2)

    def test_calcula_diferenca_do_medidor(self):
        """Calcula consumo como diferença entre leituras acumuladas."""
        self.assertAlmostEqual(
            calcular_consumo_por_leitura(1250.5, 1200.0),
            50.5,
        )

    def test_rejeita_leitura_atual_menor(self):
        """Rejeita regressão na leitura do medidor."""
        with self.assertRaises(ValueError):
            calcular_consumo_por_leitura(100.0, 150.0)


class TestBancoConsumo(unittest.TestCase):
    """Testa inclusão, filtro e remoção de registros no SQLite."""

    def setUp(self):
        """Cria banco isolado para não alterar o arquivo do projeto."""
        diretorio_temporario = tempfile.TemporaryDirectory()
        self.addCleanup(diretorio_temporario.cleanup)
        self.caminho = Path(diretorio_temporario.name) / "consumo.db"
        criar_banco(self.caminho)

    def test_insere_lista_filtra_e_remove(self):
        """Verifica persistência, filtro por data e remoção no SQLite."""
        identificador = inserir_consumo_energia(
            self.caminho,
            "DIARIO",
            3.25,
            data_registro="2026-11-01T12:00:00",
            leitura_medidor=1250.5,
            observacao="Teste",
        )

        registros = listar_consumo_energia(
            self.caminho,
            periodicidade="DIARIO",
            data_inicial=date(2026, 11, 1),
            data_final=date(2026, 11, 30),
        )

        self.assertEqual(len(registros), 1)
        self.assertEqual(registros[0]["id"], identificador)
        self.assertEqual(registros[0]["consumo_kwh"], 3.25)
        self.assertTrue(
            remover_consumo_energia(self.caminho, identificador)
        )
        self.assertEqual(
            listar_consumo_energia(self.caminho),
            [],
        )

    def test_rejeita_periodicidade_invalida(self):
        """Não permite gravar uma periodicidade fora das opções suportadas."""
        with self.assertRaises(ValueError):
            inserir_consumo_energia(
                self.caminho,
                "ANUAL",
                10.0,
                data_registro="2026-11-01T12:00:00",
            )

    def test_rejeita_consumo_negativo(self):
        """Impede persistência de consumo negativo."""
        with self.assertRaises(ValueError):
            inserir_consumo_energia(
                self.caminho,
                "MENSAL",
                -1.0,
                data_registro="2026-11-01T12:00:00",
            )


class TestConsolidacaoConsumo(unittest.TestCase):
    """Testa soma, média, custo e resultado sem registros."""

    def test_total_media_e_custo(self):
        """Calcula total, média e custo apenas para a periodicidade selecionada."""
        registros = [
            {
                "periodicidade": "DIARIO",
                "consumo_kwh": 2.0,
            },
            {
                "periodicidade": "DIARIO",
                "consumo_kwh": 4.0,
            },
            {
                "periodicidade": "MENSAL",
                "consumo_kwh": 100.0,
            },
        ]

        resultado = consolidar_consumo(registros, "DIARIO", 0.75)

        self.assertAlmostEqual(resultado["consumo_kwh"], 6.0)
        self.assertAlmostEqual(resultado["media_kwh"], 3.0)
        self.assertAlmostEqual(resultado["custo_estimado"], 4.5)

    def test_sem_registros(self):
        """Retorna totais zerados quando não existem registros compatíveis."""
        resultado = consolidar_consumo([], "SEMANAL", 1.2)
        self.assertEqual(resultado["consumo_kwh"], 0.0)
        self.assertEqual(resultado["media_kwh"], 0.0)
        self.assertEqual(resultado["custo_estimado"], 0.0)


if __name__ == "__main__":
    unittest.main()
