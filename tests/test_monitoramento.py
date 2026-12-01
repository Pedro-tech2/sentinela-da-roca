"""Testes de leitura simulada e interpretação da resposta da bateria."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from coletor.config import Configuracao
from coletor.estados import Estado
from coletor.monitoramento import (
    Simulador,
    coletar_leitura,
    coletar_leitura_real,
    ler_bateria,
)


class TestLeituraBateria(unittest.TestCase):
    """Testa a interpretação do JSON do Termux:API sem acessar o celular."""

    @patch("coletor.monitoramento.subprocess.run")
    def test_interpreta_bateria_carregando(self, executar):
        """Interpreta conexão à tomada e percentual da resposta JSON."""
        executar.return_value = Mock(
            stdout=json.dumps(
                {"plugged": "PLUGGED_AC", "status": "CHARGING", "percentage": 74}
            )
        )

        self.assertEqual(ler_bateria(), (True, 74))
        executar.assert_called_once()

    @patch("coletor.monitoramento.subprocess.run")
    def test_interpreta_bateria_desconectada(self, executar):
        """Reconhece bateria descarregando sem carregador conectado."""
        executar.return_value = Mock(
            stdout=json.dumps(
                {"plugged": "UNPLUGGED", "status": "DISCHARGING", "percentage": 31}
            )
        )

        self.assertEqual(ler_bateria(), (False, 31))

    @patch("coletor.monitoramento.subprocess.run")
    def test_resposta_invalida_gera_erro_explicito(self, executar):
        """Falha explicitamente diante de um valor plugged desconhecido."""
        executar.return_value = Mock(stdout='{"plugged": "UNKNOWN", "percentage": 40}')

        with self.assertRaises(ValueError):
            ler_bateria()


class TestSimulacao(unittest.TestCase):
    """Testa leituras simuladas e a separação entre bateria e testes de rede."""

    def setUp(self):
        """Cria configuração simulada e banco temporário para os testes."""
        self.pasta = TemporaryDirectory()
        self.addCleanup(self.pasta.cleanup)
        self.config = Configuracao(
            router_ip="",
            intervalo_segundos=1,
            host_internet="8.8.8.8",
            telegram_bot_token="",
            telegram_chat_id="",
            simulacao=True,
            caminho_banco=Path(self.pasta.name) / "sentinela.db",
        )

    def test_ciclo_simula_estados_e_bateria(self):
        """Percorre o ciclo simulado e verifica seus estados possíveis."""
        simulador = Simulador()
        leituras = [coletar_leitura(self.config, simulador) for _ in range(19)]
        estados = {
            "ENERGIA" if not leitura.plugado else
            "ROTEADOR" if leitura.roteador_ok is False else
            "INTERNET" if leitura.internet_ok is False else "OK"
            for leitura in leituras
        }

        self.assertEqual(estados, {"OK", "ENERGIA", "ROTEADOR", "INTERNET"})
        self.assertTrue(all(0 <= leitura.percentual_bateria <= 100 for leitura in leituras))

    def test_simulacao_exige_objeto_simulador(self):
        """Não permite iniciar simulação sem um gerador de leituras."""
        with self.assertRaises(ValueError):
            coletar_leitura(self.config)

    @patch("coletor.monitoramento.testar_host")
    @patch("coletor.monitoramento.ler_bateria", return_value=(False, 65))
    def test_sem_energia_nao_testa_hosts(self, ler, testar):
        """Evita ping de roteador e internet quando a bateria descarrega."""
        config_real = Configuracao(
            router_ip="192.168.1.1",
            intervalo_segundos=60,
            host_internet="8.8.8.8",
            telegram_bot_token="",
            telegram_chat_id="",
            simulacao=False,
            caminho_banco=self.config.caminho_banco,
        )

        leitura = coletar_leitura_real(config_real)

        self.assertEqual(leitura.roteador_ok, None)
        self.assertEqual(leitura.internet_ok, None)
        testar.assert_not_called()
        ler.assert_called_once()


if __name__ == "__main__":
    unittest.main()
