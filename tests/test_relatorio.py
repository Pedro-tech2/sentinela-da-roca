"""Testes para os relatórios Markdown e CSV."""

import csv
import unittest
from datetime import date, datetime, timezone
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from coletor.banco import criar_banco, encerrar_evento, inserir_evento
from dashboard.dados import carregar_dados
from dashboard.relatorio import gerar_relatorios


class TestRelatorios(unittest.TestCase):
    """Verifica estrutura e conteúdo dos downloads Markdown e CSV."""

    def setUp(self):
        """Prepara banco temporário e relógio fixo para resultados previsíveis."""
        self.pasta = TemporaryDirectory()
        self.addCleanup(self.pasta.cleanup)
        self.banco = Path(self.pasta.name) / "sentinela.db"
        criar_banco(self.banco)
        self.agora = datetime(2026, 10, 30, 12, 0, tzinfo=timezone.utc)

    def test_gera_markdown_e_csv_com_resumo_e_eventos(self):
        """Inclui totais, evento aberto e linhas exportáveis nos dois formatos."""
        evento = inserir_evento(
            self.banco,
            "ENERGIA",
            "2026-10-29T12:00:00+00:00",
        )
        encerrar_evento(
            self.banco,
            evento,
            "2026-10-29T12:03:00+00:00",
        )
        inserir_evento(
            self.banco,
            "INTERNET",
            "2026-10-30T10:00:00+00:00",
        )
        eventos, _ = carregar_dados(self.banco)

        markdown, conteudo_csv = gerar_relatorios(
            eventos,
            date(2026, 10, 29),
            date(2026, 10, 30),
            60,
            self.agora,
        )

        self.assertIn("Quantidade de eventos:** 2", markdown)
        self.assertIn("Duração total fora do ar:** 2 h 3 min", markdown)
        self.assertIn("Até 10 maiores interrupções", markdown)
        self.assertIn("Energia", markdown)
        self.assertIn("Em andamento", markdown)

        linhas = list(csv.DictReader(StringIO(conteudo_csv), delimiter=";"))
        self.assertEqual(len(linhas), 2)
        self.assertEqual(linhas[0]["tipo"], "ENERGIA")
        self.assertEqual(linhas[0]["duracao_segundos"], "180")
        self.assertEqual(linhas[1]["situacao"], "EM_ANDAMENTO")

    def test_relatorio_lista_no_maximo_dez_maiores(self):
        """Limita a seção de maiores quedas a dez registros."""
        for numero in range(12):
            inicio = "2026-10-29T{:02d}:00:00-03:00".format(numero)
            evento = inserir_evento(self.banco, "ROTEADOR", inicio)
            fim = "2026-10-29T{:02d}:30:00-03:00".format(numero)
            encerrar_evento(self.banco, evento, fim)
        eventos, _ = carregar_dados(self.banco)

        markdown, _ = gerar_relatorios(
            eventos,
            date(2026, 10, 29),
            date(2026, 10, 29),
            60,
            self.agora,
        )

        secao_maiores = markdown.split("## Até 10 maiores interrupções", 1)[1]
        secao_maiores = secao_maiores.split("## Eventos do período", 1)[0]
        linhas_tabela = [
            linha for linha in secao_maiores.splitlines() if linha.startswith("| Roteador")
        ]
        self.assertEqual(len(linhas_tabela), 10)

    def test_periodo_invalido_e_intervalo_invalido_sao_rejeitados(self):
        """Valida período e intervalo antes de gerar os arquivos."""
        with self.assertRaises(ValueError):
            gerar_relatorios(
                [],
                date(2026, 10, 30),
                date(2026, 10, 29),
                60,
                self.agora,
            )
        with self.assertRaises(ValueError):
            gerar_relatorios(
                [],
                date(2026, 10, 29),
                date(2026, 10, 30),
                0,
                self.agora,
            )

    def test_relatorio_vazio_tem_cabecalho_csv(self):
        """Gera resumo vazio e mantém cabeçalho válido no CSV."""
        markdown, conteudo_csv = gerar_relatorios(
            [],
            date(2026, 10, 29),
            date(2026, 10, 30),
            60,
            self.agora,
        )
        linhas = list(csv.reader(StringIO(conteudo_csv), delimiter=";"))

        self.assertIn("Nenhum evento no período", markdown)
        self.assertEqual(
            linhas[0],
            ["tipo", "inicio", "fim", "duracao_segundos", "situacao"],
        )
        self.assertEqual(len(linhas), 1)


if __name__ == "__main__":
    unittest.main()
