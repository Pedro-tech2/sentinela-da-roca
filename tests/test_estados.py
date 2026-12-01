"""Testes da classificação e do debounce, sem acesso a hardware ou rede."""

import unittest
from datetime import datetime, timedelta, timezone

from coletor.estados import DetectorEventos, Estado, Leitura, classificar_estado


class TestClassificacao(unittest.TestCase):
    """Garante prioridade correta e tratamento de leituras incompletas."""

    def test_prioriza_queda_de_energia(self):
        """Energia prevalece sobre falhas de rede na mesma amostra."""
        leitura = Leitura(datetime.now(timezone.utc), False, 70, False, False)
        self.assertEqual(classificar_estado(leitura), Estado.ENERGIA)

    def test_prioriza_roteador_sobre_internet(self):
        """Roteador inacessível torna desnecessária a classificação da internet."""
        leitura = Leitura(datetime.now(timezone.utc), True, 70, False, None)
        self.assertEqual(classificar_estado(leitura), Estado.ROTEADOR)

    def test_detecta_internet_fora(self):
        """Reconhece internet indisponível com roteador acessível."""
        leitura = Leitura(datetime.now(timezone.utc), True, 70, True, False)
        self.assertEqual(classificar_estado(leitura), Estado.INTERNET)

    def test_detecta_estado_normal(self):
        """Reconhece quando energia, roteador e internet estão funcionando."""
        leitura = Leitura(datetime.now(timezone.utc), True, 70, True, True)
        self.assertEqual(classificar_estado(leitura), Estado.OK)

    def test_leitura_incompleta_e_erro(self):
        """Rejeita dados insuficientes para classificar uma falha de rede."""
        leitura = Leitura(datetime.now(timezone.utc), True, 70, None, None)
        with self.assertRaises(ValueError):
            classificar_estado(leitura)


class TestDebounce(unittest.TestCase):
    """Verifica abertura, fechamento e troca de categoria sem duplicação."""

    def setUp(self):
        """Prepara um instante fixo e um detector inicialmente normal."""
        self.inicio = datetime(2026, 10, 29, 12, 0, tzinfo=timezone.utc)
        self.detector = DetectorEventos()

    def test_abre_apenas_apos_duas_leituras_ruins(self):
        """Aplica debounce e usa a primeira leitura ruim como início estimado."""
        self.assertEqual(
            self.detector.atualizar(Estado.INTERNET, self.inicio), []
        )
        acoes = self.detector.atualizar(
            Estado.INTERNET, self.inicio + timedelta(seconds=60)
        )
        self.assertEqual([acao.acao for acao in acoes], ["abrir"])
        self.assertEqual(acoes[0].data_hora, self.inicio)
        self.assertEqual(self.detector.estado_atual, Estado.INTERNET)

    def test_leitura_normal_fecha_evento(self):
        """Encerra o evento ativo ao observar retorno ao estado normal."""
        detector = DetectorEventos(Estado.ENERGIA)
        acoes = detector.atualizar(Estado.OK, self.inicio)
        self.assertEqual([acao.acao for acao in acoes], ["encerrar"])
        self.assertEqual(detector.estado_atual, Estado.OK)

    def test_transicao_entre_tipos_nao_abre_duplicado(self):
        """Troca a categoria ativa sem manter dois eventos simultâneos."""
        detector = DetectorEventos(Estado.ROTEADOR)
        primeiro = detector.atualizar(Estado.INTERNET, self.inicio)
        segundo = detector.atualizar(
            Estado.INTERNET, self.inicio + timedelta(seconds=60)
        )
        self.assertEqual(primeiro, [])
        self.assertEqual(
            [acao.acao for acao in segundo], ["encerrar", "abrir"]
        )
        self.assertEqual(detector.estado_atual, Estado.INTERNET)


if __name__ == "__main__":
    unittest.main()
