"""Dashboard Streamlit do Sentinela da Roça."""

import os
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List

import pandas as pd
import streamlit as st

from coletor.config import carregar_configuracao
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
from dashboard.dados import (
    NOMES_EVENTO,
    TIPOS_EVENTO,
    carregar_dados,
    contagens_por_tipo,
    converter_data_hora,
    duracao_evento,
    filtrar_eventos,
    obter_estado_atual,
    resumir_duracoes,
)
from dashboard.relatorio import gerar_relatorios


RAIZ_PROJETO = Path(__file__).resolve().parent.parent


def _caminho_do_banco() -> Path:
    """Obtém DATABASE_PATH da configuração ou usa o banco padrão do projeto.

    Returns:
        Caminho absoluto do arquivo SQLite.

    Raises:
        ValueError: se a configuração disponível tiver valor inválido.
    """
    try:
        return carregar_configuracao().caminho_banco
    except ValueError:
        informado = os.environ.get(
            "DATABASE_PATH", str(RAIZ_PROJETO / "sentinela.db")
        )
        caminho = Path(informado).expanduser()
        if not caminho.is_absolute():
            caminho = RAIZ_PROJETO / caminho
        return caminho


def _segundos_para_texto(segundos: float) -> str:
    """Formata duração em segundos para os indicadores do painel.

    Args:
        segundos: duração total a apresentar.
    """
    total = max(0, int(segundos))
    dias, restante = divmod(total, 86400)
    horas, restante = divmod(restante, 3600)
    minutos, _ = divmod(restante, 60)
    if dias:
        return "{} d {} h".format(dias, horas)
    if horas:
        return "{} h {} min".format(horas, minutos)
    return "{} min".format(minutos)


def _eventos_para_dataframe(
    eventos: List[Dict[str, Any]], agora: datetime
) -> pd.DataFrame:
    """Prepara eventos e campos derivados para gráficos e tabela.

    Args:
        eventos: eventos filtrados por período.
        agora: instante usado para calcular a duração de eventos abertos.

    Returns:
        DataFrame com nomes legíveis, datas e valores para visualização.
    """
    linhas = []
    for evento in eventos:
        inicio = converter_data_hora(evento["inicio"])
        fim = (
            converter_data_hora(evento["fim"])
            if evento["fim"] is not None
            else None
        )
        linhas.append(
            {
                "tipo": NOMES_EVENTO.get(evento["tipo"], evento["tipo"]),
                "inicio": inicio,
                "fim": fim,
                "duracao_segundos": duracao_evento(evento, agora),
                "hora": inicio.hour,
                "dia": inicio.date().isoformat(),
            }
        )
    return pd.DataFrame(
        linhas,
        columns=["tipo", "inicio", "fim", "duracao_segundos", "hora", "dia"],
    )


def _renderizar_monitoramento(caminho_banco: Path) -> None:
    """Monta a aba de estado atual, estatísticas e relatório de quedas.

    Args:
        caminho_banco: banco SQLite compartilhado com o coletor.
    """
    st.caption("Monitoramento de energia, roteador e conexão com a internet.")

    try:
        eventos, leituras = carregar_dados(caminho_banco)
        estado = obter_estado_atual(eventos, leituras)
    except FileNotFoundError as erro:
        st.error(str(erro))
        st.info(
            "Inicie o coletor para criar o banco ou informe o caminho correto na barra lateral."
        )
        return
    except (sqlite3.Error, ValueError) as erro:
        st.error("Não foi possível ler o banco: {}".format(erro))
        return

    agora = datetime.now().astimezone()
    colunas_status = st.columns(3)
    colunas_status[0].metric("Estado atual", estado["nome"])
    if estado["inicio"] is None:
        texto_inicio = "Sem evento ativo"
    else:
        texto_inicio = estado["inicio"].strftime("%d/%m/%Y %H:%M:%S")
    colunas_status[1].metric("Desde", texto_inicio)
    bateria = (
        "{}%".format(estado["bateria"])
        if estado["bateria"] is not None
        else "Sem dados"
    )
    colunas_status[2].metric("Bateria", bateria)
    if estado["ultima_leitura"] is None:
        texto_ultima_leitura = "Nenhuma leitura registrada"
    else:
        texto_ultima_leitura = estado["ultima_leitura"].strftime(
            "%d/%m/%Y %H:%M:%S"
        )
    st.caption(
        "Última leitura: {} | Carregador: {}".format(
            texto_ultima_leitura,
            "conectado" if estado["plugado"] else "desconectado"
            if estado["plugado"] is not None
            else "sem dados",
        )
    )
    st.caption("Leituras registradas no banco: {}".format(len(leituras)))

    st.sidebar.header("Período")
    periodo = st.sidebar.date_input(
        "Filtrar pela data de início dos eventos",
        value=(agora.date() - timedelta(days=29), agora.date()),
    )
    if (
        not isinstance(periodo, tuple)
        or len(periodo) != 2
        or any(data is None for data in periodo)
    ):
        st.info("Selecione a data inicial e a data final do período.")
        return
    data_inicial, data_final = periodo
    if data_inicial > data_final:
        st.warning("A data inicial precisa ser anterior ou igual à data final.")
        return

    eventos_filtrados = filtrar_eventos(eventos, data_inicial, data_final)
    total_segundos, media_segundos = resumir_duracoes(eventos_filtrados, agora)

    st.subheader("Resumo do período selecionado")
    indicadores = st.columns(4)
    indicadores[0].metric("Quedas", len(eventos_filtrados))
    indicadores[1].metric("Tempo total fora do ar", _segundos_para_texto(total_segundos))
    indicadores[2].metric("Duração média", _segundos_para_texto(media_segundos))
    indicadores[3].metric(
        "Eventos ainda abertos",
        sum(evento["fim"] is None for evento in eventos_filtrados),
    )

    inicio_semana = agora.date() - timedelta(days=agora.weekday())
    inicio_mes = agora.date().replace(day=1)
    eventos_semana = filtrar_eventos(eventos, inicio_semana, agora.date())
    eventos_mes = filtrar_eventos(eventos, inicio_mes, agora.date())
    contagens_semana = contagens_por_tipo(eventos_semana)
    contagens_mes = contagens_por_tipo(eventos_mes)

    st.subheader("Quedas por tipo")
    colunas_tipos = st.columns(len(TIPOS_EVENTO))
    for coluna, tipo in zip(colunas_tipos, TIPOS_EVENTO):
        coluna.metric(
            "{} nesta semana".format(NOMES_EVENTO[tipo]),
            contagens_semana[tipo],
        )
    colunas_tipos = st.columns(len(TIPOS_EVENTO))
    for coluna, tipo in zip(colunas_tipos, TIPOS_EVENTO):
        coluna.metric(
            "{} neste mês".format(NOMES_EVENTO[tipo]),
            contagens_mes[tipo],
        )

    dataframe = _eventos_para_dataframe(eventos_filtrados, agora)
    colunas_graficos = st.columns(2)
    with colunas_graficos[0]:
        st.subheader("Quedas por dia")
        if dataframe.empty:
            st.info("Não há eventos no período selecionado.")
        else:
            por_dia = pd.crosstab(dataframe["dia"], dataframe["tipo"])
            datas_periodo = pd.date_range(data_inicial, data_final, freq="D").strftime(
                "%Y-%m-%d"
            )
            por_dia = por_dia.reindex(datas_periodo, fill_value=0)
            st.bar_chart(por_dia)

    with colunas_graficos[1]:
        st.subheader("Distribuição por horário")
        if dataframe.empty:
            st.info("Não há eventos para distribuir por horário.")
        else:
            por_hora = dataframe.groupby("hora").size().reindex(range(24), fill_value=0)
            por_hora.index.name = "Hora do dia"
            st.bar_chart(por_hora)

    st.subheader("Eventos recentes no período")
    if dataframe.empty:
        st.info("Nenhum evento iniciado no período selecionado.")
    else:
        tabela = dataframe.sort_values("inicio", ascending=False).head(50).copy()
        tabela["início"] = tabela["inicio"].dt.strftime("%d/%m/%Y %H:%M:%S")
        tabela["fim"] = tabela["fim"].dt.strftime("%d/%m/%Y %H:%M:%S")
        tabela["duração"] = tabela["duracao_segundos"].map(_segundos_para_texto)
        st.dataframe(
            tabela[["tipo", "início", "fim", "duração"]].rename(
                columns={"tipo": "Tipo", "fim": "Fim"}
            ),
            width="stretch",
            hide_index=True,
        )

    st.caption(
        "As contagens e o filtro consideram a data de início de cada evento. "
        "Eventos abertos têm duração calculada até o momento atual."
    )

    st.subheader("Baixar relatório do período")
    try:
        intervalo_segundos = carregar_configuracao().intervalo_segundos
        conteudo_markdown, conteudo_csv = gerar_relatorios(
            eventos_filtrados,
            data_inicial,
            data_final,
            intervalo_segundos,
            agora,
        )
    except ValueError as erro:
        st.error("Não foi possível gerar o relatório: {}".format(erro))
        return

    nome_periodo = "{}_a_{}".format(
        data_inicial.isoformat(), data_final.isoformat()
    )
    colunas_download = st.columns(2)
    colunas_download[0].download_button(
        "Baixar relatório Markdown",
        data=conteudo_markdown,
        file_name="relatorio_sentinela_roca_{}.md".format(nome_periodo),
        mime="text/markdown",
        width="stretch",
    )
    colunas_download[1].download_button(
        "Baixar eventos CSV",
        data=conteudo_csv.encode("utf-8-sig"),
        file_name="eventos_sentinela_roca_{}.csv".format(nome_periodo),
        mime="text/csv",
        width="stretch",
    )


def _renderizar_consumo(caminho_banco: Path) -> None:
    """Monta a aba para registrar e analisar consumo residencial.

    Args:
        caminho_banco: banco SQLite usado para salvar e consultar registros.
    """
    st.caption("Registros periódicos do consumo residencial de energia.")
    criar_banco(caminho_banco)

    try:
        tarifa_kwh = carregar_configuracao().tarifa_kwh
    except ValueError as erro:
        st.error("Configuração inválida: {}".format(erro))
        return

    st.subheader("Novo lançamento")
    periodicidade = st.selectbox(
        "Periodicidade",
        options=("DIARIO", "SEMANAL", "MENSAL"),
        format_func=lambda valor: {
            "DIARIO": "Diário",
            "SEMANAL": "Semanal",
            "MENSAL": "Mensal",
        }[valor],
    )
    data_registro = st.date_input("Data do registro", value=datetime.now().date())

    modo = st.radio(
        "Modo de entrada",
        options=("Valor direto", "Watts + horas", "Leitura do medidor"),
        horizontal=True,
    )

    consumo_kwh: float
    leitura_medidor = None
    if modo == "Valor direto":
        consumo_kwh = st.number_input(
            "Consumo (kWh)",
            min_value=0.0,
            step=0.1,
            format="%.3f",
        )
    elif modo == "Watts + horas":
        potencia = st.number_input(
            "Potência (Watts)", min_value=0.0, step=100.0, format="%.1f"
        )
        horas = st.number_input(
            "Tempo de uso (horas)", min_value=0.0, step=0.5, format="%.2f"
        )
        try:
            consumo_kwh = watts_para_kwh(potencia, horas)
        except ValueError as erro:
            st.warning(str(erro))
            consumo_kwh = -1.0
        st.caption("Consumo calculado: **{:.3f} kWh**".format(max(0.0, consumo_kwh)))
    else:
        leitura_atual = st.number_input(
            "Leitura atual do medidor (kWh)",
            min_value=0.0,
            step=1.0,
            format="%.3f",
        )
        registros_anteriores = listar_consumo_energia(
            caminho_banco, periodicidade=periodicidade
        )
        anterior = next(
            (
                registro
                for registro in registros_anteriores
                if registro["leitura_medidor"] is not None
            ),
            None,
        )
        if anterior is None:
            # A primeira leitura do medidor é referência, não consumo do período.
            st.info("Informe uma primeira leitura. Ela será usada como referência.")
            consumo_kwh = 0.0
            leitura_medidor = leitura_atual
        else:
            try:
                consumo_kwh = calcular_consumo_por_leitura(
                    leitura_atual, float(anterior["leitura_medidor"])
                )
            except ValueError as erro:
                st.warning(str(erro))
                consumo_kwh = -1.0
            else:
                leitura_medidor = leitura_atual
        if consumo_kwh >= 0:
            st.caption(
                "Consumo calculado pela diferença: **{:.3f} kWh**".format(
                    consumo_kwh
                )
            )

    observacao = st.text_input("Observação (opcional)", max_chars=300)
    if st.button("Salvar registro", type="primary", width="stretch"):
        if consumo_kwh < 0:
            st.error("Preencha um consumo válido antes de salvar.")
        else:
            try:
                data_iso = "{}T12:00:00".format(data_registro.isoformat())
                inserir_consumo_energia(
                    caminho_banco,
                    periodicidade,
                    consumo_kwh,
                    data_registro=data_iso,
                    leitura_medidor=leitura_medidor,
                    observacao=observacao,
                )
            except (ValueError, sqlite3.Error) as erro:
                st.error("Não foi possível salvar: {}".format(erro))
            else:
                st.success("Registro de consumo salvo.")
                st.rerun()

    agora = datetime.now().astimezone()
    st.subheader("Consumo no período")
    periodo_consumo = st.date_input(
        "Filtrar registros",
        value=(agora.date() - timedelta(days=29), agora.date()),
        key="periodo_consumo",
    )
    if (
        not isinstance(periodo_consumo, tuple)
        or len(periodo_consumo) != 2
        or any(data is None for data in periodo_consumo)
    ):
        st.info("Selecione a data inicial e a data final.")
        return

    data_inicial, data_final = periodo_consumo
    if data_inicial > data_final:
        st.warning("A data inicial precisa ser anterior ou igual à data final.")
        return

    registros = listar_consumo_energia(
        caminho_banco,
        periodicidade=periodicidade,
        data_inicial=data_inicial,
        data_final=data_final,
    )
    resumo = consolidar_consumo(registros, periodicidade, tarifa_kwh)

    colunas = st.columns(3)
    colunas[0].metric("Consumo total", "{:.3f} kWh".format(resumo["consumo_kwh"]))
    colunas[1].metric("Consumo médio", "{:.3f} kWh".format(resumo["media_kwh"]))
    colunas[2].metric(
        "Custo estimado",
        "R$ {:.2f}".format(resumo["custo_estimado"]),
    )
    st.caption("Tarifa configurada: R$ {:.4f}/kWh".format(tarifa_kwh))

    if registros:
        dataframe = pd.DataFrame(
            [
                {
                    "Data": registro["data_registro"][:10],
                    "kWh": float(registro["consumo_kwh"]),
                    "Leitura medidor": (
                        float(registro["leitura_medidor"])
                        if registro["leitura_medidor"] is not None
                        else None
                    ),
                    "Observação": registro["observacao"] or "",
                }
                for registro in reversed(registros)
            ]
        )
        st.subheader("Evolução do consumo")
        st.line_chart(dataframe.set_index("Data")["kWh"])

        st.subheader("Histórico")
        tabela = dataframe.sort_values("Data", ascending=False)
        st.dataframe(tabela, width="stretch", hide_index=True)

        # Separador e decimal seguem convenções comuns de planilhas brasileiras.
        csv_bytes = tabela.to_csv(index=False, sep=";", decimal=",").encode(
            "utf-8-sig"
        )
        markdown_linhas = [
            "# Histórico de consumo de energia",
            "",
            "| Data | kWh | Leitura medidor | Observação |",
            "|---|---:|---:|---|",
        ]
        for _, linha in tabela.iterrows():
            leitura = (
                "{:.3f}".format(linha["Leitura medidor"])
                if pd.notna(linha["Leitura medidor"])
                else "-"
            )
            markdown_linhas.append(
                "| {} | {:.3f} | {} | {} |".format(
                    linha["Data"],
                    linha["kWh"],
                    leitura,
                    str(linha["Observação"]).replace("|", "\\|"),
                )
            )
        markdown = "\n".join(markdown_linhas) + "\n"

        downloads = st.columns(2)
        downloads[0].download_button(
            "Baixar histórico CSV",
            data=csv_bytes,
            file_name="consumo_energia_{}.csv".format(periodicidade.lower()),
            mime="text/csv",
            width="stretch",
        )
        downloads[1].download_button(
            "Baixar histórico Markdown",
            data=markdown,
            file_name="consumo_energia_{}.md".format(periodicidade.lower()),
            mime="text/markdown",
            width="stretch",
        )
    else:
        st.info("Nenhum registro de consumo no período selecionado.")


def _renderizar_painel() -> None:
    """Configura a página e encaminha cada aba para seu componente.

    O caminho do banco pode ser ajustado pelo campo lateral ou por
    ``DATABASE_PATH`` no ambiente.
    """
    st.set_page_config(
        page_title="Sentinela da Roça", page_icon="🌱", layout="wide"
    )
    st.title("🌱 Sentinela da Roça")

    try:
        caminho_banco = _caminho_do_banco()
    except ValueError as erro:
        st.error("Configuração inválida: {}".format(erro))
        return

    st.sidebar.header("Configuração")
    caminho_digitado = st.sidebar.text_input(
        "Caminho do banco SQLite",
        value=str(caminho_banco),
        help="Você também pode configurar este caminho com DATABASE_PATH.",
    )
    caminho_banco = Path(caminho_digitado).expanduser()
    if not caminho_banco.is_absolute():
        caminho_banco = RAIZ_PROJETO / caminho_banco

    abas = st.tabs(["Monitoramento de Quedas", "Consumo de Energia"])
    with abas[0]:
        _renderizar_monitoramento(caminho_banco)
    with abas[1]:
        _renderizar_consumo(caminho_banco)


if __name__ == "__main__":
    _renderizar_painel()
