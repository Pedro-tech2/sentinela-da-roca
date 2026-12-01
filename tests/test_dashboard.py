"""Testes dos cálculos e consultas usados pelo dashboard."""

import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from coletor.banco import criar_banco, inserir_evento, inserir_leitura
from dashboard.dados import (
    carregar_dados,
    contagens_por_tipo,
    duracao_evento,
    filtrar_eventos,
    obter_estado_atual,
    resumir_duracoes,
)


class TestDadosDashboard(unittest.TestCase):
    """Valida consultas, filtros, estado e cálculos apresentados no painel."""

    def setUp(self):
        """Cria banco SQLite temporário sem depender dos dados locais."""
        self.pasta = TemporaryDirectory()
        self.addCleanup(self.pasta.cleanup)
        self.banco = Path(self.pasta.name) / "sentinela.db"
        criar_banco(self.banco)

    def test_le_e_filtra_eventos_por_data_de_inicio(self):
        """Filtra pelo dia local em que cada evento começou."""
        inserir_evento(
            self.banco, "ENERGIA", "2026-10-28T23:30:00-03:00"
        )
        inserir_evento(
            self.banco, "INTERNET", "2026-10-29T08:00:00-03:00"
        )
        eventos, leituras = carregar_dados(self.banco)

        filtrados = filtrar_eventos(
            eventos, date(2026, 10, 29), date(2026, 10, 29)
        )

        self.assertEqual(len(filtrados), 1)
        self.assertEqual(filtrados[0]["tipo"], "INTERNET")
        self.assertEqual(leituras, [])

    def test_calcula_duracao_e_contagens_do_periodo(self):
        """Resume durações abertas e conta categorias no período."""
        inserir_evento(
            self.banco,
            "ENERGIA",
            "2026-10-29T12:00:00+00:00",
        )
        inserir_evento(
            self.banco,
            "ROTEADOR",
            "2026-10-29T13:00:00+00:00",
        )
        eventos, _ = carregar_dados(self.banco)
        agora = datetime(2026, 10, 29, 12, 10, tzinfo=timezone.utc)

        duracao = duracao_evento(eventos[0], agora)
        total, media = resumir_duracoes(eventos, agora)
        contagens = contagens_por_tipo(eventos)

        self.assertEqual(duracao, 0)
        self.assertEqual(total, 600)
        self.assertEqual(media, 300)
        self.assertEqual(contagens["ENERGIA"], 1)
        self.assertEqual(contagens["ROTEADOR"], 1)
        self.assertEqual(contagens["INTERNET"], 0)

    def test_estado_atual_usa_evento_aberto(self):
        """Prioriza o evento ainda aberto ao determinar o estado atual."""
        inserir_evento(
            self.banco, "INTERNET", "2026-10-29T12:00:00-03:00"
        )
        eventos, leituras = carregar_dados(self.banco)

        estado = obter_estado_atual(eventos, leituras)

        self.assertEqual(estado["tipo"], "INTERNET")
        self.assertEqual(estado["nome"], "Internet/operadora")

    def test_estado_atual_usa_leitura_mais_recente(self):
        """Usa a amostra mais recente quando não há evento aberto."""
        inserir_leitura(
            self.banco, True, 80, True, True, "2026-10-29T12:00:00-03:00"
        )
        inserir_leitura(
            self.banco, True, 79, True, False, "2026-10-29T12:01:00-03:00"
        )
        eventos, leituras = carregar_dados(self.banco)

        estado = obter_estado_atual(eventos, leituras)

        self.assertEqual(estado["tipo"], "INTERNET")

    def test_banco_inexistente_gera_erro(self):
        """Reporta explicitamente um caminho de banco inexistente."""
        with self.assertRaises(FileNotFoundError):
            carregar_dados(Path(self.pasta.name) / "inexistente.db")


if __name__ == "__main__":
    unittest.main()
