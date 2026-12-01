"""Testes da fila e do envio das notificações."""

import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import requests

from coletor.banco import (
    buscar_eventos,
    buscar_notificacoes_pendentes,
    criar_banco,
    encerrar_evento,
    inserir_evento,
)
from coletor.config import Configuracao
from coletor.estados import DetectorEventos, Leitura
from coletor.main import _processar_leitura
from coletor.notificacoes import enviar_fila_pendente


class TestFilaNotificacoes(unittest.TestCase):
    """Testa persistência da fila e respostas Telegram simuladas."""

    def setUp(self):
        """Cria banco isolado e credenciais fictícias para cada caso."""
        self.pasta = TemporaryDirectory()
        self.addCleanup(self.pasta.cleanup)
        self.banco = Path(self.pasta.name) / "sentinela.db"
        criar_banco(self.banco)
        self.config = Configuracao(
            router_ip="",
            intervalo_segundos=60,
            host_internet="8.8.8.8",
            telegram_bot_token="token-teste",
            telegram_chat_id="chat-teste",
            simulacao=True,
            caminho_banco=self.banco,
        )

    def test_evento_e_fechamento_entram_na_fila(self):
        """Enfileira notificações de abertura e fechamento em ordem."""
        evento_id = inserir_evento(
            self.banco,
            "INTERNET",
            "2026-10-29T12:00:00+00:00",
            "Falha detectada.",
        )
        encerrar_evento(
            self.banco,
            evento_id,
            "2026-10-29T12:05:00+00:00",
            "Internet voltou.",
        )

        pendentes = buscar_notificacoes_pendentes(self.banco)
        self.assertEqual(
            [notificacao["tipo"] for notificacao in pendentes],
            ["ABERTURA", "FECHAMENTO"],
        )
        self.assertEqual(buscar_eventos(self.banco)[0]["notificado"], 0)

    @patch("coletor.notificacoes.requests.post")
    def test_fila_e_marcada_apos_resposta_bem_sucedida(self, post):
        """Confirma mensagens e evento somente após resposta positiva da API."""
        evento_id = inserir_evento(
            self.banco,
            "ENERGIA",
            "2026-10-29T12:00:00+00:00",
            "Energia caiu.",
        )
        encerrar_evento(
            self.banco,
            evento_id,
            "2026-10-29T12:02:00+00:00",
            "Energia voltou.",
        )
        resposta = Mock()
        resposta.json.return_value = {"ok": True}
        post.return_value = resposta

        enviadas = enviar_fila_pendente(self.banco, self.config)

        self.assertEqual(enviadas, 2)
        self.assertEqual(buscar_notificacoes_pendentes(self.banco), [])
        self.assertEqual(buscar_eventos(self.banco)[0]["notificado"], 1)
        self.assertEqual(post.call_count, 2)
        self.assertEqual(post.call_args.kwargs["json"]["chat_id"], "chat-teste")

    @patch("coletor.notificacoes.requests.post")
    def test_falha_de_envio_preserva_fila(self, post):
        """Mantém pendente a mensagem quando ocorre timeout de rede."""
        inserir_evento(
            self.banco,
            "ROTEADOR",
            "2026-10-29T12:00:00+00:00",
            "Roteador fora.",
        )
        post.side_effect = requests.Timeout("sem conexão")

        enviadas = enviar_fila_pendente(self.banco, self.config)

        self.assertEqual(enviadas, 0)
        self.assertEqual(len(buscar_notificacoes_pendentes(self.banco)), 1)

    @patch("coletor.notificacoes.requests.post")
    def test_log_de_falha_nao_expoe_token_da_url(self, post):
        """Garante que mensagem de exceção não revele o token no log."""
        inserir_evento(
            self.banco,
            "INTERNET",
            "2026-10-29T12:00:00+00:00",
            "Falha detectada.",
        )
        token_de_teste = "TOKEN-SENSIVEL-NA-URL"
        post.side_effect = requests.ConnectionError(
            "Falha ao acessar "
            "https://api.telegram.org/bot{}/sendMessage".format(token_de_teste)
        )

        with self.assertLogs("coletor.notificacoes", level="ERROR") as registros:
            enviadas = enviar_fila_pendente(self.banco, self.config)

        self.assertEqual(enviadas, 0)
        self.assertNotIn(token_de_teste, "\n".join(registros.output))
        self.assertIn("ConnectionError", "\n".join(registros.output))

    @patch("coletor.main.coletar_leitura")
    def test_bateria_baixa_sem_carga_enfileira_um_alerta(self, coletar):
        """Gera um alerta de bateria por ocorrência contínua abaixo do limite."""
        instante = datetime(2026, 10, 29, 12, 0).astimezone()
        coletar.side_effect = [
            Leitura(instante, False, 19, None, None),
            Leitura(instante, False, 18, None, None),
        ]
        detector = DetectorEventos()

        resultado = _processar_leitura(
            self.config, detector, None, None, False
        )
        resultado = _processar_leitura(
            self.config, detector, resultado[0], None, resultado[1]
        )

        pendentes = buscar_notificacoes_pendentes(self.banco)
        self.assertTrue(resultado[1])
        self.assertEqual(
            sum(notificacao["tipo"] == "BATERIA" for notificacao in pendentes), 1
        )

    @patch("coletor.notificacoes.requests.post")
    def test_sem_credenciais_preserva_fila_sem_tentar_http(self, post):
        """Não faz requisição e mantém a fila se faltam credenciais."""
        inserir_evento(
            self.banco,
            "INTERNET",
            "2026-10-29T12:00:00+00:00",
            "Internet fora.",
        )
        config_sem_telegram = Configuracao(
            router_ip="",
            intervalo_segundos=60,
            host_internet="8.8.8.8",
            telegram_bot_token="",
            telegram_chat_id="",
            simulacao=True,
            caminho_banco=self.banco,
        )

        enviadas = enviar_fila_pendente(self.banco, config_sem_telegram)

        self.assertEqual(enviadas, 0)
        self.assertEqual(len(buscar_notificacoes_pendentes(self.banco)), 1)
        post.assert_not_called()


if __name__ == "__main__":
    unittest.main()
