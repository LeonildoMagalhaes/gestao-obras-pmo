from datetime import date, timedelta
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from supabase import Client


def _fmt_moeda(valor: float) -> str:
    return f"R$ {valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def renderizar_modulo_graficos(
    supabase: Client,
    empreendimentos: list[dict],
    contratos: list[dict]
):
    st.title("📈 Curva S & Cronograma (Gantt)")

    if not empreendimentos:
        st.info("Cadastre primeiro um empreendimento na aba **Empreendimentos & Contratos**.")
        return

    # 1. Seleção do Empreendimento
    opcoes_emp = {
        f"{e.get('numero_transferegov') or 'Sem Transferegov'} - {e['descricao']}": e
        for e in empreendimentos
    }
    emp_label = st.selectbox("Selecione o Empreendimento:", list(opcoes_emp.keys()))
    emp_atual = opcoes_emp[emp_label]

    contratos_emp = [c for c in contratos if c["empreendimento_id"] == emp_atual["id"]]
    if not contratos_emp:
        st.warning("Este empreendimento ainda não possui contratos vinculados.")
        return

    # Carrega metas, submetas e boletins
    todas_metas = supabase.table("metas").select("*").order("codigo_meta").execute().data or []
    todas_submetas = supabase.table("submetas").select("*").order("codigo_submeta").execute().data or []
    todos_bms = supabase.table("boletins_medicao").select("*").order("periodo_fim").execute().data or []

    ids_contratos_emp = {c["id"] for c in contratos_emp}
    metas_emp = [m for m in todas_metas if m.get("contrato_id") in ids_contratos_emp]

    if not metas_emp:
        st.info("Cadastre Metas e Submetas na aba **Metas, Submetas & Medições** para visualizar os gráficos.")
        return

    ids_metas_emp = {m["id"] for m in metas_emp}
    submetas_emp = [s for s in todas_submetas if s.get("meta_id") in ids_metas_emp]
    bms_emp = [b for b in todos_bms if b.get("meta_id") in ids_metas_emp]

    # Indicadores de topo
    total_contratado = sum(float(c["valor_contrato"]) for c in contratos_emp)
    total_planejado = sum(float(m["valor_meta"]) for m in metas_emp)
    total_medido = sum(float(b["valor_medido"]) for b in bms_emp)
    perc_exec = (total_medido / total_planejado * 100) if total_planejado > 0 else 0.0

    k1, k2, k3 = st.columns(3)
    k1.metric("Valor Contratado", _fmt_moeda(total_contratado))
    k2.metric("Linha de Base (Metas)", _fmt_moeda(total_planejado))
    k3.metric("Execução Acumulada", _fmt_moeda(total_medido), f"{perc_exec:.2f}% da linha de base")

    st.divider()

    # =========================================================================
    # SEÇÃO 1: CURVA S (PLANEJADO X REALIZADO)
    # =========================================================================
    st.subheader("1. Curva S — Evolução Físico-Financeira")
    modo_curva = st.radio(
        "Unidade de visualização:",
        ["Percentual Acumulado (%)", "Valores Financeiros (R$)"],
        horizontal=True
    )

    # Usa submetas quando existirem para evitar dupla contagem com a meta pai
    itens_planejados = []
    for m in metas_emp:
        subs = [s for s in submetas_emp if s.get("meta_id") == m["id"]]
        if subs:
            for s in subs:
                itens_planejados.append({
                    "inicio": date.fromisoformat(s["data_inicio"]),
                    "fim": date.fromisoformat(s["data_fim"]),
                    "valor": float(s["valor_submeta"])
                })
        else:
            itens_planejados.append({
                "inicio": date.fromisoformat(m["data_inicio"]),
                "fim": date.fromisoformat(m["data_fim"]),
                "valor": float(m["valor_meta"])
            })

    # Distribuição linear diária agregada por mês (AAAA-MM)
    registros_plan = []
    for item in itens_planejados:
        ini, fim = item["inicio"], item["fim"]
        dias = max((fim - ini).days + 1, 1)
        valor_diario = item["valor"] / dias
        for d in range(dias):
            dia_corrente = ini + timedelta(days=d)
            registros_plan.append({
                "mes": dia_corrente.strftime("%Y-%m"),
                "planejado_mes": valor_diario
            })

    df_plan = (
        pd.DataFrame(registros_plan).groupby("mes", as_index=False)["planejado_mes"].sum()
        if registros_plan else pd.DataFrame(columns=["mes", "planejado_mes"])
    )

    registros_real = [
        {
            "mes": date.fromisoformat(b["periodo_fim"]).strftime("%Y-%m"),
            "realizado_mes": float(b["valor_medido"])
        }
        for b in bms_emp
    ]

    df_real = (
        pd.DataFrame(registros_real).groupby("mes", as_index=False)["realizado_mes"].sum()
        if registros_real else pd.DataFrame(columns=["mes", "realizado_mes"])
    )

    df_curva = (
        pd.merge(df_plan, df_real, on="mes", how="outer")
        .fillna(0.0)
        .sort_values("mes")
        .reset_index(drop=True)
    )

    base_calculo = total_planejado if total_planejado > 0 else 1.0
    df_curva["plan_acum_rs"] = df_curva["planejado_mes"].cumsum()
    df_curva["plan_acum_perc"] = (df_curva["plan_acum_rs"] / base_calculo) * 100

    # Interrompe a linha realizada após o último mês com boletim registrado
    if registros_real:
        ultimo_mes_bm = max(r["mes"] for r in registros_real)
        real_acum_rs = df_curva["realizado_mes"].cumsum()
        df_curva["real_acum_rs"] = [
            val if m <= ultimo_mes_bm else None
            for m, val in zip(df_curva["mes"], real_acum_rs)
        ]
        df_curva["real_acum_perc"] = [
            (val / base_calculo) * 100 if val is not None else None
            for val in df_curva["real_acum_rs"]
        ]
    else:
        df_curva["real_acum_rs"] = None
        df_curva["real_acum_perc"] = None

    fig_curva = go.Figure()

    if modo_curva == "Percentual Acumulado (%)":
        fig_curva.add_trace(go.Scatter(
            x=df_curva["mes"],
            y=df_curva["plan_acum_perc"],
            mode="lines+markers",
            name="Planejado Acumulado (%)",
            line=dict(color="#1f77b4", width=3),
            hovertemplate="Mês: %{x}<br>Planejado: %{y:.2f}%<extra></extra>"
        ))
        fig_curva.add_trace(go.Scatter(
            x=df_curva["mes"],
            y=df_curva["real_acum_perc"],
            mode="lines+markers",
            name="Realizado Acumulado (%)",
            line=dict(color="#2ca02c", width=3),
            hovertemplate="Mês: %{x}<br>Realizado: %{y:.2f}%<extra></extra>"
        ))
        fig_curva.update_yaxes(title_text="Avanço Acumulado (%)", ticksuffix="%", rangemode="tozero")
    else:
        fig_curva.add_trace(go.Scatter(
            x=df_curva["mes"],
            y=df_curva["plan_acum_rs"],
            mode="lines+markers",
            name="Planejado Acumulado (R$)",
            line=dict(color="#1f77b4", width=3),
            hovertemplate="Mês: %{x}<br>Planejado: R$ %{y:,.2f}<extra></extra>"
        ))
        fig_curva.add_trace(go.Scatter(
            x=df_curva["mes"],
            y=df_curva["real_acum_rs"],
            mode="lines+markers",
            name="Realizado Acumulado (R$)",
            line=dict(color="#2ca02c", width=3),
            hovertemplate="Mês: %{x}<br>Realizado: R$ %{y:,.2f}<extra></extra>"
        ))
        fig_curva.update_yaxes(title_text="Valor Acumulado (R$)", tickprefix="R$ ", rangemode="tozero")

    fig_curva.update_layout(
        xaxis_title="Competência (Ano-Mês)",
        hovermode="x unified",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        margin=dict(l=20, r=20, t=40, b=20),
        height=420
    )
    st.plotly_chart(fig_curva, use_container_width=True)

    with st.expander("📋 Ver Tabela Mensal da Curva S"):
        df_tabela = df_curva.copy()
        df_tabela.columns = [
            "Competência",
            "Planejado Mês (R$)",
            "Realizado Mês (R$)",
            "Planejado Acum. (R$)",
            "Planejado Acum. (%)",
            "Realizado Acum. (R$)",
            "Realizado Acum. (%)"
        ]
        st.dataframe(
            df_tabela,
            use_container_width=True,
            hide_index=True,
            column_config={
                "Planejado Mês (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
                "Realizado Mês (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
                "Planejado Acum. (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
                "Planejado Acum. (%)": st.column_config.NumberColumn(format="%.2f%%"),
                "Realizado Acum. (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
                "Realizado Acum. (%)": st.column_config.NumberColumn(format="%.2f%%")
            }
        )

    st.divider()

    # =========================================================================
    # SEÇÃO 2: CRONOGRAMA DE GANTT (METAS E SUBMETAS)
    # =========================================================================
    st.subheader("2. Cronograma Físico (Gantt)")

    linhas_gantt = []
    for m in metas_emp:
        bms_m = [b for b in bms_emp if b.get("meta_id") == m["id"]]
        medido_m = sum(float(b["valor_medido"]) for b in bms_m)
        val_m = float(m["valor_meta"])
        perc_m = (medido_m / val_m * 100) if val_m > 0 else 0.0

        ini_m = date.fromisoformat(m["data_inicio"])
        fim_m = date.fromisoformat(m["data_fim"])
        fim_m_vis = fim_m + timedelta(days=1) if fim_m == ini_m else fim_m

        cod_m = m.get("codigo_meta") or "M"
        linhas_gantt.append({
            "Atividade": f"🎯 [{cod_m}] {m['descricao']}",
            "Início": ini_m.isoformat(),
            "Término": fim_m_vis.isoformat(),
            "Data Início": ini_m.strftime("%d/%m/%Y"),
            "Data Término": fim_m.strftime("%d/%m/%Y"),
            "Tipo": "Meta",
            "Valor Planejado": _fmt_moeda(val_m),
            "Valor Medido": _fmt_moeda(medido_m),
            "Execução": f"{perc_m:.2f}%"
        })

        subs_m = [s for s in submetas_emp if s.get("meta_id") == m["id"]]
        for s in subs_m:
            bms_s = [b for b in bms_emp if b.get("submeta_id") == s["id"]]
            medido_s = sum(float(b["valor_medido"]) for b in bms_s)
            val_s = float(s["valor_submeta"])
            perc_s = (medido_s / val_s * 100) if val_s > 0 else 0.0

            ini_s = date.fromisoformat(s["data_inicio"])
            fim_s = date.fromisoformat(s["data_fim"])
            fim_s_vis = fim_s + timedelta(days=1) if fim_s == ini_s else fim_s

            cod_s = s.get("codigo_submeta") or "S"
            linhas_gantt.append({
                "Atividade": f"   ↳ [{cod_s}] {s['descricao']}",
                "Início": ini_s.isoformat(),
                "Término": fim_s_vis.isoformat(),
                "Data Início": ini_s.strftime("%d/%m/%Y"),
                "Data Término": fim_s.strftime("%d/%m/%Y"),
                "Tipo": "Submeta",
                "Valor Planejado": _fmt_moeda(val_s),
                "Valor Medido": _fmt_moeda(medido_s),
                "Execução": f"{perc_s:.2f}%"
            })

    df_gantt = pd.DataFrame(linhas_gantt)
    altura_gantt = max(350, len(df_gantt) * 48 + 100)

    fig_gantt = px.timeline(
        df_gantt,
        x_start="Início",
        x_end="Término",
        y="Atividade",
        color="Tipo",
        text="Execução",
        color_discrete_map={"Meta": "#0d47a1", "Submeta": "#42a5f5"},
        hover_data={
            "Início": False,
            "Término": False,
            "Tipo": True,
            "Data Início": True,
            "Data Término": True,
            "Valor Planejado": True,
            "Valor Medido": True,
            "Execução": True
        }
    )
    fig_gantt.update_yaxes(autorange="reversed", title_text="")
    fig_gantt.update_xaxes(title_text="Linha do Tempo")
    fig_gantt.update_traces(textposition="outside")
    fig_gantt.update_layout(
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        margin=dict(l=20, r=40, t=40, b=20),
        height=altura_gantt
    )
    st.plotly_chart(fig_gantt, use_container_width=True)
